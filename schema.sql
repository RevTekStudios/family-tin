PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, nickname TEXT NOT NULL, password TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_themes (
 user INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 theme TEXT NOT NULL CHECK(theme IN ('cranberry','blue','green'))
);
CREATE TABLE IF NOT EXISTS firebase_identities (
 uid TEXT PRIMARY KEY, user INTEGER NOT NULL UNIQUE REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS tins (
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('personal','family'))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_personal ON tins(owner) WHERE kind='personal';
UPDATE tins SET name=(SELECT nickname FROM users WHERE id=tins.owner) || '''s Tin'
WHERE kind='personal' AND name='My Tin';
CREATE TABLE IF NOT EXISTS members (
 tin INTEGER REFERENCES tins(id), user INTEGER REFERENCES users(id), PRIMARY KEY(tin,user)
);
CREATE TABLE IF NOT EXISTS shares (
 tin INTEGER REFERENCES tins(id), user INTEGER REFERENCES users(id), PRIMARY KEY(tin,user)
);
CREATE TABLE IF NOT EXISTS invites (
 token TEXT PRIMARY KEY, tin INTEGER NOT NULL REFERENCES tins(id), email TEXT NOT NULL,
 expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invite_senders (
 token TEXT PRIMARY KEY REFERENCES invites(token) ON DELETE CASCADE,
 user INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS transfers (
 tin INTEGER PRIMARY KEY REFERENCES tins(id), recipient INTEGER NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS recipes (
 id INTEGER PRIMARY KEY, tin INTEGER NOT NULL REFERENCES tins(id), author INTEGER NOT NULL REFERENCES users(id),
 name TEXT NOT NULL, origin TEXT NOT NULL, ingredients TEXT NOT NULL, directions TEXT NOT NULL,
 notes TEXT NOT NULL, collection TEXT NOT NULL, shush INTEGER NOT NULL DEFAULT 0 CHECK(shush IN (0,1))
);
CREATE TABLE IF NOT EXISTS photos (
 id INTEGER PRIMARY KEY, recipe INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
 mime TEXT NOT NULL, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS photo_objects (
 photo INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
 object_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
 user INTEGER REFERENCES users(id), recipe INTEGER REFERENCES recipes(id) ON DELETE CASCADE, PRIMARY KEY(user,recipe)
);
CREATE TABLE IF NOT EXISTS saved_ingredients (
 user INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 key TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(user,key)
);
CREATE TABLE IF NOT EXISTS collections (
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 name TEXT NOT NULL COLLATE NOCASE, UNIQUE(owner,name)
);
CREATE TABLE IF NOT EXISTS collection_recipes (
 collection INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
 recipe INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
 PRIMARY KEY(collection,recipe)
);
INSERT OR IGNORE INTO collections(owner,name)
 SELECT DISTINCT author,trim(collection) FROM recipes WHERE trim(collection)<>'';
INSERT OR IGNORE INTO collection_recipes(collection,recipe)
 SELECT c.id,r.id FROM recipes r JOIN collections c ON c.owner=r.author AND c.name=trim(r.collection)
 WHERE trim(r.collection)<>'';
