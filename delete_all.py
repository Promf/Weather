import psycopg2
from clickhouse_connect import get_client as ClickHouseClient

# Конфигурация подключения к PostgreSQL
POSTGRES_CONFIG = {
    "dbname": "weather",       # Имя базы данных
    "user": "postgres",        # Имя пользователя
    "password": "password",    # Пароль к базе данных
    "host": "localhost",       # Хост подключения
    "port": 5432,              # Порт подключения
}

# Конфигурация подключения к ClickHouse
CLICKHOUSE_CONFIG = {
    "host": "localhost",       # Имя хоста
    "port": 8123,              # HTTP-порт ClickHouse
    "username": "default",     # Имя пользователя
    "password": "",            # Пароль
}

def drop_postgres_tables():
    try:
        conn = psycopg2.connect(**POSTGRES_CONFIG)
        cur = conn.cursor()
        # Удаляем таблицы measurement, period и city, если они существуют
        cur.execute("DROP TABLE IF EXISTS measurement CASCADE;")
        cur.execute("DROP TABLE IF EXISTS period CASCADE;")
        cur.execute("DROP TABLE IF EXISTS city CASCADE;")
        conn.commit()
        print("[PostgreSQL] Все таблицы успешно удалены.")
    except Exception as e:
        print(f"[PostgreSQL] Ошибка при удалении таблиц: {e}")
    finally:
        cur.close()
        conn.close()

def drop_clickhouse_table():
    try:
        client = ClickHouseClient(**CLICKHOUSE_CONFIG)
        # Удаляем таблицу weather_data, если она существует
        client.command("DROP TABLE IF EXISTS weather_data;")
        print("[ClickHouse] Таблица weather_data успешно удалена.")
    except Exception as e:
        print(f"[ClickHouse] Ошибка при удалении таблицы: {e}")

if __name__ == "__main__":
    drop_postgres_tables()
    drop_clickhouse_table()