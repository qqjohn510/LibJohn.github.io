-- Migration 002: Local offline catalog snapshot table for seminaries without public OPAC
CREATE TABLE IF NOT EXISTS local_catalog_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    isbn TEXT NOT NULL DEFAULT '',
    isbn_norm TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    title_norm TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT '',
    publisher TEXT NOT NULL DEFAULT '',
    year TEXT NOT NULL DEFAULT '',
    call_number TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    item_status TEXT NOT NULL DEFAULT 'Available',
    opac_url TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_local_cat_isbn ON local_catalog_items(isbn_norm);
CREATE INDEX IF NOT EXISTS idx_local_cat_title ON local_catalog_items(title_norm);
