-- ============================================================================
-- KawalUangKita — Skema Database MySQL / MariaDB
-- Kepatuhan Regulasi: UU KIP (UU No. 14/2008) & UU PDP (UU No. 27/2022)
-- ============================================================================

CREATE DATABASE IF NOT EXISTS `kawal_uang_kita`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `kawal_uang_kita`;

-- ----------------------------------------------------------------------------
-- 1. Tabel `regions`: Data agregat APBD per wilayah & tahun anggaran
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `regions` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `code` VARCHAR(32) NOT NULL,
  `name` VARCHAR(120) NOT NULL,
  `fiscal_year` SMALLINT UNSIGNED NOT NULL DEFAULT 2025,
  `total_text` VARCHAR(48) NOT NULL,
  `planned_amount` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `realized_amount` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `remaining_amount` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `realization_pct` DECIMAL(5, 2) NOT NULL DEFAULT 0.00,
  `summary_json` JSON NOT NULL,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_regions_code` (`code`),
  KEY `idx_regions_fiscal_year` (`fiscal_year`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 2. Tabel `sectors`: 12 Sektor urusan daerah per wilayah
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `sectors` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `region_code` VARCHAR(32) NOT NULL,
  `sector_code` VARCHAR(32) NOT NULL,
  `emoji` VARCHAR(16) NOT NULL,
  `icon` VARCHAR(64) NOT NULL,
  `name` VARCHAR(100) NOT NULL,
  `full_name` VARCHAR(180) NOT NULL,
  `budget_text` VARCHAR(48) NOT NULL,
  `plan_text` VARCHAR(48) NOT NULL,
  `actual_text` VARCHAR(48) NOT NULL,
  `pct` DECIMAL(5, 2) NOT NULL DEFAULT 0.00,
  `status_text` VARCHAR(64) NOT NULL,
  `bar_class` VARCHAR(64) NOT NULL DEFAULT '',
  `focus` TEXT NOT NULL,
  `tag` VARCHAR(64) NOT NULL,
  `featured` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_sectors_region_sector` (`region_code`, `sector_code`),
  KEY `idx_sectors_region` (`region_code`),
  KEY `idx_sectors_code` (`sector_code`),
  KEY `idx_sectors_featured` (`region_code`, `featured`),
  CONSTRAINT `fk_sectors_region`
    FOREIGN KEY (`region_code`) REFERENCES `regions` (`code`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 3. Tabel `projects`: Paket pengadaan hasil cross-match SIRUP, LPSE & Inaproc
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `projects` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `tender_id` VARCHAR(100) NOT NULL,
  `region_code` VARCHAR(32) NOT NULL,
  `sector_code` VARCHAR(32) NOT NULL,
  `title` VARCHAR(255) NOT NULL,
  `description` TEXT NOT NULL,
  `contract_amount` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `contract_text` VARCHAR(48) NOT NULL,
  `benchmark_amount` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `benchmark_text` VARCHAR(48) NOT NULL,
  `diff_pct` DECIMAL(8, 2) NOT NULL DEFAULT 0.00,
  `vendor_name` VARCHAR(200) NOT NULL,
  `status` ENUM('wajar', 'dicek', 'flag') NOT NULL DEFAULT 'wajar',
  `status_label` VARCHAR(100) NOT NULL,
  `source_portal` VARCHAR(150) NOT NULL,
  `scraped_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_projects_tender_id` (`tender_id`),
  KEY `idx_projects_region_sector` (`region_code`, `sector_code`),
  KEY `idx_projects_status` (`status`),
  KEY `idx_projects_diff_pct` (`region_code`, `diff_pct`),
  KEY `idx_projects_title` (`title`(100)),
  KEY `idx_projects_vendor` (`vendor_name`(100)),
  CONSTRAINT `fk_projects_region`
    FOREIGN KEY (`region_code`) REFERENCES `regions` (`code`)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `fk_projects_sector`
    FOREIGN KEY (`region_code`, `sector_code`) REFERENCES `sectors` (`region_code`, `sector_code`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 4. Tabel `project_items`: Rincian satuan barang/jasa per paket pengadaan
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `project_items` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `project_id` INT UNSIGNED NOT NULL,
  `item_name` VARCHAR(255) NOT NULL,
  `spec_kak` TEXT NOT NULL,
  `qty` INT UNSIGNED NOT NULL DEFAULT 1,
  `apbd_unit_price` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `apbd_price_text` VARCHAR(64) NOT NULL,
  `inaproc_unit_price` DECIMAL(20, 2) NOT NULL DEFAULT 0.00,
  `inaproc_price_text` VARCHAR(64) NOT NULL,
  `diff_pct` DECIMAL(8, 2) NOT NULL DEFAULT 0.00,
  `status` ENUM('wajar', 'dicek', 'flag') NOT NULL DEFAULT 'wajar',
  `diff_label` VARCHAR(64) NOT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_items_project_id` (`project_id`),
  KEY `idx_items_status` (`status`),
  CONSTRAINT `fk_project_items_project`
    FOREIGN KEY (`project_id`) REFERENCES `projects` (`id`)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 5. Tabel `scrape_logs`: Log eksekusi pipeline scraping multi-sumber
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `scrape_logs` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `source_name` VARCHAR(64) NOT NULL,
  `region_code` VARCHAR(32) NULL,
  `records_fetched` INT UNSIGNED NOT NULL DEFAULT 0,
  `records_upserted` INT UNSIGNED NOT NULL DEFAULT 0,
  `status` VARCHAR(32) NOT NULL,
  `error_message` TEXT NULL,
  `executed_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_scrape_logs_source_exec` (`source_name`, `executed_at`),
  KEY `idx_scrape_logs_region` (`region_code`),
  CONSTRAINT `fk_scrape_logs_region`
    FOREIGN KEY (`region_code`) REFERENCES `regions` (`code`)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
