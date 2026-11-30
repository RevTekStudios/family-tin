from firestore_store import KEYS


class SQLiteStore:
    def __init__(self, connection):
        self.connection = connection

    def find(self, table, **where):
        suffix = " AND ".join(f"{column}=?" for column in where)
        query = f"SELECT * FROM {table}" + (f" WHERE {suffix}" if suffix else "")
        return [dict(record) for record in self.connection.execute(query, tuple(where.values()))]

    def put(self, table, **record):
        columns = ",".join(record)
        placeholders = ",".join("?" for _ in record)
        keys = ",".join(KEYS[table])
        updates = ",".join(f"{column}=excluded.{column}" for column in record if column not in KEYS[table])
        conflict = f"DO UPDATE SET {updates}" if updates else "DO NOTHING"
        result = self.connection.execute(
            f"INSERT INTO {table}({columns}) VALUES({placeholders}) ON CONFLICT({keys}) {conflict}",
            tuple(record.values()),
        )
        return record.get("id", result.lastrowid)

    def delete(self, table, **where):
        suffix = " AND ".join(f"{column}=?" for column in where)
        self.connection.execute(f"DELETE FROM {table} WHERE {suffix}", tuple(where.values()))

    def commit(self):
        self.connection.commit()
