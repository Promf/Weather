import requests
import psycopg2
from clickhouse_connect import get_client as ClickHouseClient
import matplotlib.pyplot as plt
import argparse
from datetime import datetime, timedelta
import time

# Конфигурация подключения к PostgreSQL
POSTGRES_CONFIG = {
    "dbname": "weather",       # Имя базы данных
    "user": "postgres",        # Имя пользователя
    "password": "password",    # Пароль к базе данных
    "host": "localhost",       # Хост для подключения
    "port": 5432,              # Порт для подключения
}

# Конфигурация подключения к ClickHouse
CLICKHOUSE_CONFIG = {
    "host": "localhost",       # Хост для подключения
    "port": 8123,              # HTTP-порт ClickHouse
    "username": "default",     # Имя пользователя
    "password": "",            # Пароль
}

def init_postgres_tables():
    """
    Создаёт необходимые таблицы в PostgreSQL, если они ещё не существуют.
    Таблицы: city, period, measurement.
    """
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
    print("[PostgreSQL] Таблицы успешно созданы.")

def fetch_weather_data(city, start_date, end_date):
    """
    Выполняет запрос к API Open-Meteo для получения данных о погоде.
    """
    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": city["latitude"],
        "longitude": city["longitude"],
        "start_date": start_date,
        "end_date": end_date,
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": "auto",
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    if "daily" not in data:
        print(f"Ошибка: данные 'daily' отсутствуют для {city['name']}")
        return None
    return data


# PostgreSQL: работа таблицами

def cache_data_postgres(city_name, start_date, end_date, weather_data):
    """
    Сохраняет данные о погоде в PostgreSQL.
    Таблицы:
      - city (населённый пункт)
      - period (запрошенный период для каждого города)
      - measurement (погодные показатели по дням для каждого периода)
    Если данные по определённым датам уже существуют, они не обновляются.
    """
    conn = psycopg2.connect(**POSTGRES_CONFIG)
    cur = conn.cursor()

    # Вставка города
    cur.execute("INSERT INTO city (name) VALUES (%s) ON CONFLICT (name) DO NOTHING RETURNING id;", (city_name,))
    city_id_row = cur.fetchone()
    if city_id_row:
        city_id = city_id_row[0]
    else:
        cur.execute("SELECT id FROM city WHERE name = %s;", (city_name,))
        city_id = cur.fetchone()[0]

    # Вставка периода. Если такой период уже есть – он не создаётся заново
    cur.execute("""
        INSERT INTO period (city_id, start_date, end_date)
        VALUES (%s, %s, %s)
        ON CONFLICT DO NOTHING RETURNING id;
    """, (city_id, start_date, end_date))
    period_id_row = cur.fetchone()
    if period_id_row:
        period_id = period_id_row[0]
    else:
        cur.execute("SELECT id FROM period WHERE city_id = %s AND start_date = %s AND end_date = %s;",
                    (city_id, start_date, end_date))
        period_id = cur.fetchone()[0]

    # Вставка погодных данных
    weather_records = []
    for date_str, tmax, tmin in zip(
            weather_data["daily"]["time"],
            weather_data["daily"]["temperature_2m_max"],
            weather_data["daily"]["temperature_2m_min"]
        ):
        weather_records.append((period_id, date_str, tmax, tmin))

    start_time = time.time()
    for record in weather_records:
        cur.execute("""
            INSERT INTO measurement (period_id, date, temperature_max, temperature_min)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING;
        """, record)
    conn.commit()
    end_time = time.time()

    cur.close()
    conn.close()
    print(f"[DEBUG] Данные для города {city_name} успешно сохранены в PostgreSQL.")
    return end_time - start_time

def get_cached_data_postgres(city_name, start_date, end_date):
    """
    Получает данные из PostgreSQL для указанного периода.
    Объединяет записи из различных периодов, попадающих в запрошенный интервал.
    """
    conn = psycopg2.connect(**POSTGRES_CONFIG)
    cur = conn.cursor()
    cur.execute("SELECT id FROM city WHERE name = %s;", (city_name,))
    city_row = cur.fetchone()
    if not city_row:
        conn.close()
        return None
    city_id = city_row[0]

    cur.execute("""
        SELECT m.date, m.temperature_max, m.temperature_min 
        FROM measurement m
        JOIN period p on m.period_id = p.id
        WHERE p.city_id = %s AND m.date BETWEEN %s AND %s
        ORDER BY m.date;
    """, (city_id, start_date, end_date))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    if rows:
        return {
            "daily": {
                "time": [r[0].isoformat() for r in rows],
                "temperature_2m_max": [r[1] for r in rows],
                "temperature_2m_min": [r[2] for r in rows],
            }
        }
    return None

def get_or_fetch_data_postgres(city_name, start_date, end_date, city_coords):
    """
    Возвращает данные из PostgreSQL, при отсутствии данных запрашивает API и кэширует новые показатели.
    Если запрошенные даты частично есть в кэше, запрашивает только недостающие.
    """
    cached_data = get_cached_data_postgres(city_name, start_date, end_date)
    all_dates = set((datetime.strptime(start_date, "%Y-%m-%d") +
                     timedelta(days=i)).strftime("%Y-%m-%d")
                    for i in range((datetime.strptime(end_date, "%Y-%m-%d")
                                    - datetime.strptime(start_date, "%Y-%m-%d")).days + 1))
    cached_dates = set(cached_data["daily"]["time"]) if cached_data else set()
    missing_dates = sorted(list(all_dates - cached_dates))

    if missing_dates:
        print(f"Недостающие данные для города {city_name}: {missing_dates[0]} → {missing_dates[-1]}")
        missing_start_date = missing_dates[0]
        missing_end_date = missing_dates[-1]
        missing_data = fetch_weather_data(city_coords, missing_start_date, missing_end_date)
        if missing_data:
            t = cache_data_postgres(city_name, missing_start_date, missing_end_date, missing_data)
            if cached_data:
                cached_data["daily"]["time"].extend(missing_data["daily"]["time"])
                cached_data["daily"]["temperature_2m_max"].extend(missing_data["daily"]["temperature_2m_max"])
                cached_data["daily"]["temperature_2m_min"].extend(missing_data["daily"]["temperature_2m_min"])
                fetch_type = "Добавил недостающие данные"
            else:
                cached_data = missing_data
                fetch_type = "Полностью из API"
            return cached_data, t, fetch_type
    else:
        if cached_data:
            print(f"[INFO] Все данные для города {city_name} уже закэшированы.")
            return cached_data, 0, "Полностью из кэша"
        else:
            print(f"[INFO] Нет данных в кэше для города {city_name}. Запрашиваем из API.")
            full_data = fetch_weather_data(city_coords, start_date, end_date)
            if full_data:
                t = cache_data_postgres(city_name, start_date, end_date, full_data)
                return full_data, t, "Полностью из API"
    return None, 0, "Нет данных"


# ClickHouse: кэширование с денормализованной структурой

def cache_data_clickhouse(city_name, start_date, end_date, weather_data):
    """
    Сохраняет данные о погоде в ClickHouse.
    В таблице сохраняются сведения о периоде запроса, что позволяет анализировать быстродействие.
    """
    client = ClickHouseClient(**CLICKHOUSE_CONFIG)
    client.command("""
        CREATE TABLE IF NOT EXISTS weather_data (
            city_name String,
            period_start Date,
            period_end Date,
            date Date,
            temperature_max Float32,
            temperature_min Float32
        ) ENGINE = MergeTree()
        PARTITION BY toYYYYMM(date)
        ORDER BY (city_name, date)
    """)

    rows = [
        (city_name,
         datetime.strptime(start_date, "%Y-%m-%d").date(),
         datetime.strptime(end_date, "%Y-%m-%d").date(),
         datetime.strptime(date, "%Y-%m-%d").date(),
         tmax, tmin)
        for date, tmax, tmin in zip(
            weather_data["daily"]["time"],
            weather_data["daily"]["temperature_2m_max"],
            weather_data["daily"]["temperature_2m_min"]
        )
    ]
    start_time = time.time()
    client.insert("weather_data", rows, ["city_name", "period_start", "period_end", "date", "temperature_max", "temperature_min"])
    end_time = time.time()
    print(f"[DEBUG] Данные для города {city_name} успешно сохранены в ClickHouse.")
    return end_time - start_time

def get_cached_data_clickhouse(city_name, start_date, end_date):
    """
    Получает данные из ClickHouse для заданного периода.
    """
    client = ClickHouseClient(**CLICKHOUSE_CONFIG)
    query = f"""
        SELECT date, temperature_max, temperature_min
        FROM weather_data
        WHERE city_name = '{city_name}' AND date BETWEEN '{start_date}' AND '{end_date}'
        ORDER BY date
    """
    start_time = time.time()
    result = client.query(query).result_rows
    end_time = time.time()
    data = {
        "daily": {
            "time": [row[0].isoformat() for row in result],
            "temperature_2m_max": [row[1] for row in result],
            "temperature_2m_min": [row[2] for row in result],
        }
    }
    return data, end_time - start_time


# Функция построения графика

def plot_weather_data(city_name, weather_data):
    """
    Строит график максимальной и минимальной температуры за указанный период.
    """
    dates = weather_data["daily"]["time"]
    tmax = weather_data["daily"]["temperature_2m_max"]
    tmin = weather_data["daily"]["temperature_2m_min"]

    plt.figure(figsize=(10, 6))
    plt.plot(dates, tmax, label="Max Temperature (°C)", color="red")
    plt.plot(dates, tmin, label="Min Temperature (°C)", color="blue")
    plt.title(f"Температуры для {city_name}")
    plt.xlabel("Дата")
    plt.ylabel("Температура (°C)")
    plt.legend()
    plt.xticks(rotation=45)
    plt.grid()
    plt.tight_layout()
    plt.show()


# Основной код

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Weather Data Downloader")
    parser.add_argument("start_date", type=str, help="Начальная дата в формате YYYY-MM-DD")
    parser.add_argument("end_date", type=str, help="Конечная дата в формате YYYY-MM-DD")
    args = parser.parse_args()

    # Инициализация таблиц в PostgreSQL
    init_postgres_tables()

    # Выбор населённых пунктов:
    # 1. Пункт, начинающийся с буквы имени (например, "Архангельск") в России
    # 2. Пункт, начинающийся с буквы фамилии (например, "Амстердам") в стране, не граничащей с Россией
    cities = [
        {"name": "Архангельск", "latitude": 64.539, "longitude": 40.518},  # Россия
        {"name": "Амстердам", "latitude": 52.3676, "longitude": 4.9041},     # Нидерланды
    ]

    for city in cities:
        print(f"\n[Тест для города {city['name']}]\n")

        # Кэширование данных в PostgreSQL
        data_pg, insert_time_pg, fetch_type = get_or_fetch_data_postgres(
            city["name"], args.start_date, args.end_date, city
        )

        if data_pg:
            print(f"[Результат] Данные для города {city['name']} получены способом: {fetch_type}")
            print(f"[PostgreSQL] Время вставки: {insert_time_pg:.2f} секунд\n")

            # Кэширование в ClickHouse
            insert_time_ch = cache_data_clickhouse(city["name"], args.start_date, args.end_date, data_pg)
            print(f"[ClickHouse] Время вставки: {insert_time_ch:.2f} секунд\n")

            # Выборка из ClickHouse для измерения быстродействия
            data_ch, select_time_ch = get_cached_data_clickhouse(city["name"], args.start_date, args.end_date)
            print(f"[ClickHouse] Время выборки: {select_time_ch:.2f} секунд\n")

            # Построение графика (на основе данных из PostgreSQL)
            print(f"[INFO] Построение графика для города {city['name']}...")
            plot_weather_data(city["name"], data_pg)
        else:
            print(f"[ERROR] Не удалось получить данные для города {city['name']}.")