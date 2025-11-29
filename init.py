import psycopg2

def init_postgres_tables():
    conn = psycopg2.connect(**POSTGRES_CONFIG)
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS city (
        id SERIAL PRIMARY KEY,
        name VARCHAR(100) UNIQUE NOT NULL
    );

    CREATE TABLE IF NOT EXISTS period (
        id SERIAL PRIMARY KEY,
        city_id INTEGER REFERENCES city(id),
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        UNIQUE(city_id, start_date, end_date)
    );

    CREATE TABLE IF NOT EXISTS measurement (
        id SERIAL PRIMARY KEY,
        period_id INTEGER REFERENCES period(id),
        date DATE NOT NULL,
        temperature_max FLOAT,
        temperature_min FLOAT,
        UNIQUE(period_id, date)
    );
    """)
    conn.commit()
    cur.close()
    conn.close()
    print("Таблицы PostgreSQL созданы.")

if __name__ == "__main__":
    # инициализируем таблицы перед запуском основной логики
    init_postgres_tables()
