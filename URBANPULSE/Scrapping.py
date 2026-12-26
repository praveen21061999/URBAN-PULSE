import requests
import pandas as pd
import mysql.connector
from getpass import getpass

api_url = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"

batch_size = 5000
total_batches = 20
all_records =[]

for batch_no in range(total_batches):
    params = {
        "$limit": batch_size,
        "$offset": batch_no * batch_size,
        "$order":"unique_key DESC"
    }
    response = requests.get(api_url,params=params,timeout=120)
    response.raise_for_status()
    batch = response.json()

    all_records.extend(batch)
    print("Batch",batch_no + 1,"| Total:", len(all_records))

columns = ["unique_key", "created_date", "closed_date", "agency",
           "complaint_type", "borough", "status", "latitude", "longitude"]

df = pd.DataFrame(all_records).reindex(columns=columns)
df = df.drop_duplicates(subset="unique_key")
df = df.replace(["Unspecified", "N/A"], pd.NA)

for col in ["created_date", "closed_date"]:
    df[col] = pd.to_datetime(df[col], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")

df = df.astype(object).where(df.notna(), None)
rows = list(df.itertuples(index=False, name=None))

print("Rows ready:", len(rows))
print(rows[0])

conn = mysql.connector.connect(
    host="localhost",
    user="sa",
    port=3306,
    password="Denmark",
    database="nyc_data"
)

cursor = conn.cursor()

sql = """
INSERT INTO complaints
(unique_key, created_date, closed_date, agency, complaint_type,
 borough, status, latitude, longitude)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    status = VALUES(status),
    closed_date = VALUES(closed_date)
"""

insert_size = 5000

for i in range(0, len(rows), insert_size):
    cursor.executemany(sql, rows[i:i + insert_size])
    conn.commit()
    print("Inserted:", min(i + insert_size, len(rows)))

cursor.close()
conn.close()