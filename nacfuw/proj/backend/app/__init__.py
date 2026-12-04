import os, threading, time, secrets
from flask import Flask, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

load_dotenv()
def _normalize_db_url(u):
    # Hosts hand out postgres:// or postgresql:// links; the app needs the psycopg driver name.
    if u.startswith('postgres://'): u='postgresql://'+u[len('postgres://'):]
    if u.startswith('postgresql://'): u='postgresql+psycopg://'+u[len('postgresql://'):]
    return u

db = SQLAlchemy()
migrate = Migrate()
limiter = Limiter(key_func=get_remote_address, default_limits=[])

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv('SECRET_KEY', 'dev-only-change-me'),
        SQLALCHEMY_DATABASE_URI=_normalize_db_url(os.getenv('DATABASE_URL') or 'sqlite:///election-dev.db'),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={'pool_pre_ping':True,'pool_recycle':240},   # free databases (Neon) suspend when idle; reconnect cleanly
        JWT_SECRET=os.getenv('JWT_SECRET', 'dev-only-change-me-too'),
        UPLOAD_FOLDER=os.getenv('UPLOAD_FOLDER', 'uploads'),
        MAX_CONTENT_LENGTH=int(os.getenv('MAX_CONTENT_LENGTH', 5 * 1024 * 1024)),
    )
    if test_config: app.config.update(test_config)
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=1)   # behind the host's proxy: real client IP (rate limits) and https links
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    db.init_app(app); migrate.init_app(app, db); limiter.init_app(app)
    CORS(app, origins=os.getenv('CORS_ORIGINS', 'http://localhost:5173').split(','), supports_credentials=True)
    from . import models
    from .routes import api
    app.register_blueprint(api, url_prefix='/api')
    if app.config.get('AUTO_INIT_DB',True):
        with app.app_context():
            try: db.create_all()          # existing tables/data are kept; only missing tables are created
            except Exception as ex: app.logger.warning('create_all skipped: %s',ex)   # another worker may have created them
            if os.getenv('AUTO_MIGRATE_SQLITE','1')=='1' and db.engine.dialect.name=='postgresql':
                from .migrate_sqlite import migrate_sqlite_to_postgres
                for src in [os.getenv('SQLITE_SOURCE'),os.path.join(app.instance_path,'election-dev.db'),os.path.join(os.getcwd(),'instance','election-dev.db')]:
                    if src and os.path.exists(src):
                        try: migrate_sqlite_to_postgres(src,db.engine,logger=app.logger)   # only copies into an EMPTY database
                        except Exception as ex: app.logger.error('SQLite import failed: %s',ex)
                        break
            if os.getenv('AUTO_APPLY_INTEGRITY','1')=='1':
                from .integrity import apply_integrity
                apply_integrity(db,app.logger)   # PostgreSQL only; skipped on SQLite
            ensure_secrets(app)
            seed_super_admin(app)
    if not app.config.get('TESTING') and os.getenv('AUTO_CLOSE_SCHEDULER','1')=='1': start_scheduler(app)
    _serve_frontend(app)
    @app.get('/api/health')
    def health(): return jsonify(status='ok', service='NACOMES FUWUKARI elections API')
    return app


def seed_super_admin(app):
    """Optional: create the first super admin from SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD when no admin exists yet."""
    from .models import Admin
    from argon2 import PasswordHasher
    email=(os.getenv('SUPER_ADMIN_EMAIL') or '').lower().strip(); pw=os.getenv('SUPER_ADMIN_PASSWORD') or ''
    if email and len(pw)>=6 and Admin.query.count()==0:
        db.session.add(Admin(email=email,password_hash=PasswordHasher().hash(pw),role='super_admin')); db.session.commit()
        app.logger.info('Initial super admin created: %s',email)

def start_scheduler(app):
    """Background loop that closes elections the moment their countdown ends (requests also check, so it is doubly safe)."""
    if getattr(app,'_scheduler_started',False): return
    app._scheduler_started=True
    interval=int(os.getenv('AUTO_CLOSE_INTERVAL','5'))
    ext=os.getenv('KEEP_AWAKE_URL') or os.getenv('RENDER_EXTERNAL_URL')
    def loop():
        from .routes import sync_elections, OPEN_STATES
        from .models import Election
        import urllib.request
        last=0
        while True:
            time.sleep(interval)
            try:
                with app.app_context():
                    sync_elections()
                    # Free hosts sleep when idle. While an election is open, ping ourselves so it stays awake.
                    if ext and time.time()-last>600:
                        last=time.time()
                        if Election.query.filter(Election.status.in_(list(OPEN_STATES))).count():
                            urllib.request.urlopen(ext.rstrip('/')+'/api/health',timeout=20).read()
                    db.session.remove()
            except Exception as ex: app.logger.warning('auto-close check failed: %s',ex)
    threading.Thread(target=loop,daemon=True,name='election-auto-close').start()


def ensure_secrets(app):
    """If SECRET_KEY / JWT_SECRET are not provided, generate strong ones once and keep them in the database."""
    from .models import AppSetting
    from sqlalchemy.exc import IntegrityError
    try:
        for name,default in {'SECRET_KEY':'dev-only-change-me','JWT_SECRET':'dev-only-change-me-too'}.items():
            if app.config.get(name)!=default: continue
            row=db.session.get(AppSetting,name)
            if not row:
                db.session.add(AppSetting(key=name,value=secrets.token_urlsafe(48)))
                try: db.session.commit()
                except IntegrityError: db.session.rollback()
                row=db.session.get(AppSetting,name)
            app.config[name]=row.value
    except Exception as ex: app.logger.warning('could not load generated secrets: %s',ex)

def _serve_frontend(app):
    """Serve the built React app from the same address as the API, so only one thing needs hosting."""
    dist=os.getenv('FRONTEND_DIST') or os.path.join(os.path.dirname(app.root_path),'static')
    if not os.path.exists(os.path.join(dist,'index.html')): return
    from flask import send_from_directory, abort
    @app.get('/',defaults={'path':''})
    @app.get('/<path:path>')
    def spa(path):
        if path.startswith('api/'): abort(404)
        if path and os.path.isfile(os.path.join(dist,path)): return send_from_directory(dist,path)
        return send_from_directory(dist,'index.html')
