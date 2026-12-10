# Seminary Course Outline & Library Reserve Portal

An open-source, self-hosted web portal built for theological seminary libraries and academic offices to collect course outlines, match required textbooks against library catalogs (Koha OPAC, offline CSV, or standalone mode), manage Red-Spot reserves, and streamline new book acquisitions.

專為神學院圖書館與教務處設計的開源課綱與館藏備書管理系統：支援標準課綱解析、館藏書目自動比對（Koha OPAC / 離線 CSV / 無 OPAC 模式）、紅點書（Red-Spot）分流與缺書採購池管理。

## Key Features

- **White-Label & First-Run Setup (`/setup`)**: Configure institution name, logo, academic terms, departments, and public download permissions via the web UI.
- **Flexible Catalog Integration**: Supports live **Koha OPAC** matching, **Offline CSV Catalog** (`local_csv`), or **No-OPAC** (`no_opac`) standalone mode.
- **Automated Bibliography Extraction**: Extracts Required Textbooks, Red-Spot readings, and Reference lists from `.docx` / `.pdf` outlines using rule-based parsing with optional Gemini / Cloudflare AI fallback.
- **Role-Based Access Control (RBAC)**: Separate workflows for Superadmin, Library Staff, Department Coordinators, and Lecturers.
- **Multilingual UI**: Built-in support for English, Traditional Chinese, Simplified Chinese, and Bahasa Melayu.

## Quick Start (Docker Compose)

```bash
git clone https://github.com/<your-org>/seminary-syllabus-portal.git
cd seminary-syllabus-portal
cp .env.example .env
# Edit .env and set a strong SECRET_KEY
docker compose up -d --build
```

Open `http://<your-server>:5000/setup` in your browser to create the initial Superadmin account and configure your institution settings. See [DEPLOYMENT.md](DEPLOYMENT.md) for reverse-proxy HTTPS setup and SQLite backup instructions.

## Authors & Citation / 作者與引用方式

### Maintainers & Contributors / 維護者與貢獻者

* **Eik Kent Chan** — *Seminari Theoloji Malaysia (STM) Library*  
  *Roles (CRediT):* Conceptualization, Methodology, Software, Project administration  
  *貢獻角色：* 系統構思與架構設計、書目解析方法設計、核心程式開發與專案統籌
* **Seminari Theoloji Malaysia (STM) Library**  
  *Roles (CRediT):* Resources, Validation  
  *貢獻角色：* 機構治理支持、館藏實務場域驗證與長期社群維護

### How to Cite / 學術與專題引用格式

If you reference or adapt this portal in academic papers, library reports, or conference presentations, please cite it using GitHub's **Cite this repository** button in the sidebar or the formats below:

**APA:**
> Chan, E. K., & Seminari Theoloji Malaysia (STM) Library. (2026). *Seminary Course Outline & Library Reserve Portal* (Version 1.0.0) [Computer software]. https://github.com/STM-Library/seminary-syllabus-portal

**BibTeX:**
```bibtex
@software{Chan_Seminary_Syllabus_Portal_2026,
  author = {Chan, Eik Kent and {Seminari Theoloji Malaysia (STM) Library}},
  title = {{Seminary Course Outline \& Library Reserve Portal}},
  version = {1.0.0},
  year = {2026},
  month = {12},
  license = {MIT},
  url = {https://github.com/STM-Library/seminary-syllabus-portal}
}
```

---

## License

Released under the [MIT License](LICENSE).
