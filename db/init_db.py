import os
import psycopg2
import json
from dotenv import load_dotenv

def init_db():
    load_dotenv()
    db_url = os.getenv("DB_URL")
    if not db_url:
        print("DB_URL not found in .env")
        return

    conn = psycopg2.connect(db_url)
    conn.autocommit = True
    cursor = conn.cursor()

    current_dir = os.path.dirname(os.path.abspath(__file__))
    
    schema_path = os.path.join(current_dir, "schema.sql")
    with open(schema_path, "r") as f:
        cursor.execute(f.read())
        
    print("Schema created successfully.")

    # Insert DVDs from json
    dvds_path = os.path.join(current_dir, "dvds.json")
    with open(dvds_path, "r") as f:
        dvds = json.load(f)
        
    for dvd in dvds:
        cursor.execute(
            "INSERT INTO product (id, name, price) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING;",
            (dvd["id"], dvd["title"], dvd["price"])
        )

    print("Products inserted successfully.")
    
    cursor.close()
    conn.close()
    print("Database initialization complete.")

if __name__ == "__main__":
    init_db()
