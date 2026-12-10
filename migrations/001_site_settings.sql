-- Migration 001: Ensure settings table & seed generic open-source defaults
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);

INSERT OR IGNORE INTO settings (key, value) VALUES ('site.institution_name', 'Theological Seminary');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.library_name', 'Seminary Library');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.portal_title', 'Course Outline & Reserve System');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.public_base_url', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.opac_url', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.recommend_url', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.contact_email', 'library@example.edu');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.contact_cc', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.mail_from', 'noreply@example.edu');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.logo_url', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.copyright_notice', '');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.ils_mode', 'koha_opac');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.mail_mode', 'digest');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.enabled_languages', 'en,zh,ms');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.custom_semesters', '1st Semester,2nd Semester,Year End Break');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.enable_lecturer_code', '0');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.enable_credits', '0');
INSERT OR IGNORE INTO settings (key, value) VALUES ('site.allow_public_download', '0');
