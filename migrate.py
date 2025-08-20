from app import app, db
from sqlalchemy import text

with app.app_context():
    with db.engine.connect() as conn:
        try:
            conn.execute(text('ALTER TABLE user ADD COLUMN completed_levels VARCHAR(120) DEFAULT ""'))
            print("Migration successful: 'completed_levels' column added.")
        except Exception as e:
            print("Migration skipped or failed:", e)