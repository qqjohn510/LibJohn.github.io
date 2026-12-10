-- Stage 3: Dynamic Departments
CREATE TABLE IF NOT EXISTS departments (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 100,
    is_uploadable INTEGER NOT NULL DEFAULT 1
);
