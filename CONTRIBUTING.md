# Contributing to Seminary Syllabus Portal / 參與貢獻指南

Thank you for your interest in improving the **Seminary Course Outline & Library Reserve Portal**! Maintained by the **Library of Seminari Theoloji Malaysia (STM)**, this open-source project aims to help theological libraries and academic institutions streamline course syllabus collection, reading list extraction, and library catalog matching.

感謝您關注並願意共同完善 **Seminary Course Outline & Library Reserve Portal**！本專案由**馬來西亞神學院（STM）圖書館**發起維護，旨在協助各地神學院與大專院校圖書館簡化課綱收集、書目解析與館藏比對流程。

We welcome contributions from **both librarians and developers**—you do not need to write code to make a meaningful impact.
我們誠摯歡迎**圖書館同工與資訊開發者**共同參與——即使不會寫程式，您的專業經驗依然能為社群帶來重要貢獻。

---

## Track A: Non-Code Contributions (For Librarians & Academic Staff)
## 軌道一：非程式碼貢獻（適合圖書館員與教務同工）

1. **Interface Translations / 介面多語系翻譯**
   * Currently supported: English (`en`), Traditional Chinese (`zh-Hant`), Simplified Chinese (`zh-Hans`), and Bahasa Melayu (`ms`).
   * We warmly welcome translations into **Bahasa Indonesia, Korean, Thai, Burmese, Tamil**, or other languages used in theological education.
   * Copy an existing language dictionary entry/file in the localization module, translate the UI strings, register the new language code in `site_config.py` (`enabled_languages`), and submit a Pull Request or share the file via GitHub Issues.

2. **Anonymized Sample Syllabi / 去識別化課綱範本**
   * Every seminary formats course outlines differently. Sharing anonymized `.docx` or `.pdf` sample syllabi (with lecturer names and personal contact details removed) helps us improve our built-in rule-based bibliography parser (`bib_extract.py`) for everyone.

3. **Real-World Testing & Workflow Feedback / 實機測試與流程回饋**
   * If you deploy this portal at your institution, please share your experience in **GitHub Discussions** or report bugs in **GitHub Issues** (include your OS/Docker version, ILS mode, `/health` status output, and steps to reproduce).

---

## Track B: Code & ILS Adapter Contributions (For Developers & IT Staff)
## 軌道二：程式碼與館藏系統適配器貢獻（適合開發者與資訊人員）

1. **Adding & Refining ILS Adapters / 擴充與優化圖書館系統（ILS）適配器**
   * Catalog lookup logic is decoupled inside `ils_adapter.py`, which already includes `koha_opac`, `koha_rest`, `sru` (compatible with **Evergreen, FOLIO, Ex Libris Alma, and Sierra**), `local_csv`, and `no_opac`.
   * We especially welcome:
     * **New native OPAC / REST adapters**: such as **SLiMS (Senayan)** (`slims_opac` via OPAC XML/JSON output parameters), **FOLIO** (`edge-rtac` / Inventory REST API), or **VuFind** Search API.
     * **SRU field-mapping refinements**: real-world MARCXML / Dublin Core parsing improvements for Evergreen, Alma, Sierra, or VuFind gateways.
   * Each adapter should be implemented as a self-contained class following the existing interface in `ils_adapter.py` without modifying core database routes.

2. **General Enhancements & Bug Fixes / 功能改進與錯誤修復**
   * Fork the repository and create a feature branch (`git checkout -b feat/your-feature-name`).
   * Keep the architecture lightweight, white-label, and easy to deploy via Docker Compose (`docker-compose.template.yml`).
   * **Zero Institutional Hardcoding:** Never include institution-specific names, URLs, API keys, or private catalog credentials in code or sample configs. Use environment variables (`.env.example`) or dynamic settings in `site_config.py` instead.
   * If your change alters the SQLite schema, include a clean, idempotent numbered migration script (`migrations/00X_*.sql`) compatible with `db_migrate.py`.
   * Before opening a Pull Request, verify that your local container starts cleanly and returns `"ok": true` on the `/health` endpoint.

---

## Project Governance & Long-Term Stewardship / 專案治理與長期維護原則

* **Institutional Stewardship:** The repository is hosted under the neutral `STM-Library` organization to ensure continuity beyond any single individual.
* **Co-Maintainers Welcome:** Librarians or developers from partner seminaries who actively deploy the portal and contribute reliable improvements may be invited to join as repository **Maintainers** to help review issues, test releases, and guide future roadmaps.

---

## How to Submit / 如何提交貢獻

* **Questions & Ideas / 交流與建議：** Open a thread in [GitHub Discussions](https://github.com/STM-Library/seminary-syllabus-portal/discussions).
* **Bug Reports & Files / 回報問題與提供語系檔：** Open an issue in [GitHub Issues](https://github.com/STM-Library/seminary-syllabus-portal/issues).
* **Code Changes / 提交程式碼：** Open a [Pull Request](https://github.com/STM-Library/seminary-syllabus-portal/pulls) with a clear description of the problem solved and how you tested it.
