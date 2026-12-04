from app import create_app, db
app=create_app()
@app.cli.command('init-db')
def init_db():
    db.create_all(); print('Database tables created. Run bootstrap admin only from trusted setup environment.')
