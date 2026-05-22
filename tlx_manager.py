import sqlite3
import argparse
import csv
import sys
import os

DB_PATH = 'workspace_assistant.db'

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def view_data():
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM nasa_tlx_ratings ORDER BY timestamp DESC")
            rows = cursor.fetchall()
            
            if not rows:
                print("No NASA-TLX feedback found in the database.")
                return

            header_format = "{:<19} | {:<20} | {:<10} | {:<13} | {:<15} | {:<14} | {:<15} | {:<11} | {:<6} | {:<11}"
            print(header_format.format("Timestamp", "Task ID", "User ID", "Mental Demand", "Physical Demand", "Context Switch", "Temporal Demand", "Performance", "Effort", "Frustration"))
            print("-" * 155)
            
            for r in rows:
                record = dict(r)
                timestamp = str(record.get('timestamp', '-'))[:19]
                task_id = str(record.get('task_id', '-'))[:20]
                user_id = str(record.get('user_id', '-'))[:10]
                
                print(header_format.format(
                    timestamp,
                    task_id,
                    user_id,
                    record.get('mental_demand', 0),
                    record.get('physical_demand', 0),
                    record.get('context_switching', 0),
                    record.get('temporal_demand', 0),
                    record.get('performance', 0),
                    record.get('effort', 0),
                    record.get('frustration', 0)
                ))
    except sqlite3.OperationalError as e:
        print(f"Error accessing database: {e}")

def export_data(csv_path):
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            # Select columns in a logical order instead of SELECT *
            cursor.execute("""
                SELECT 
                    id, user_id, session_id, timestamp, task_id, 
                    mental_demand, physical_demand, context_switching, 
                    temporal_demand, performance, effort, frustration, notes
                FROM nasa_tlx_ratings 
                ORDER BY timestamp ASC
            """)
            rows = cursor.fetchall()

            if not rows:
                print("No data to export.")
                return

            colnames = rows[0].keys()
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(colnames)
                for r in rows:
                    writer.writerow([r[col] for col in colnames])
            
            print(f"Successfully exported {len(rows)} records to {csv_path}")
    except Exception as e:
        print(f"Error exporting data: {e}")

def clean_data():
    try:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM nasa_tlx_ratings")
            count = cursor.fetchone()[0]
            if count == 0:
                print("Database is already empty.")
                return
                
            confirm = input(f"Are you sure you want to delete {count} records? (y/N): ")
            if confirm.lower() == 'y':
                cursor.execute("DELETE FROM nasa_tlx_ratings")
                conn.commit()
                print("Database cleaned successfully.")
            else:
                print("Operation cancelled.")
    except Exception as e:
        print(f"Error cleaning database: {e}")

def main():
    parser = argparse.ArgumentParser(description="Manage NASA-TLX feedback data.")
    parser.add_argument('--clean', action='store_true', help="Delete all NASA-TLX records from the database.")
    parser.add_argument('--export', type=str, metavar='FILE.csv', help="Export data to a CSV file.")
    
    args = parser.parse_args()
    
    if not os.path.exists(DB_PATH):
        print(f"Database {DB_PATH} not found.")
        sys.exit(1)
        
    if args.clean:
        clean_data()
    elif args.export:
        export_data(args.export)
    else:
        view_data()

if __name__ == "__main__":
    main()