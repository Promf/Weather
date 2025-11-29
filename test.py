import psycopg2

dsn = "dbname=weather user=postgres password=password host=127.0.0.1 port=5432"

try:
    conn = psycopg2.connect(dsn)
    print("✅ Connected!")
    conn.close()
except Exception as e:
    import traceback
    traceback.print_exc()
