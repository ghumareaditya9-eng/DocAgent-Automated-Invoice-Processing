# 🧪 DocAgent Benchmark & Evaluation Report

**Execution Timestamp:** `2026-11-22 10:48:15 UTC`  
**Evaluation Mode:** `OFFLINE`  
**Test Invoices Evaluated:** `25`  

## 📊 Executive Summary

| Metric | Result | Target | Status |
| :--- | :--- | :--- | :--- |
| **Rule Compliance Accuracy** | `100.0%` | `≥ 95.0%` | ✅ PASSED |
| **Anomaly Detection F1 Score** | `1.00` | `≥ 0.90` | ✅ PASSED |
| **Decision Routing Accuracy** | `100.0%` | `≥ 95.0%` | ✅ PASSED |
| **Approval Level Routing** | `100.0%` | `≥ 95.0%` | ✅ PASSED |

---

## 📋 Per-Invoice Test Results

| ID | Vendor | Amount | Validations | Anomalies | Decision | Level | Overall |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `inv_01_clean_approved_inr` | Infosys Limited | 45,360.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_02_clean_approved_usd` | Amazon Web Services | 2,484.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_03_clean_small` | Logitech | 9,500.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_04_clean_services` | Deloitte Touche Tohm | 75,040.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_05_unapproved_vendor` | QuickFix IT Solution | 22,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_06_over_budget` | Tata Consultancy Ser | 649,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |
| `inv_07_future_date` | Dell Technologies | 259,600.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |
| `inv_08_math_mismatch` | HP Inc | 20,350.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_09_missing_fields` | Google Cloud Platfor | 34,100.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_10_round_number` | Wipro Technologies | 50,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_11_high_tax` | Tech Mahindra | 28,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_12_threshold_avoidance` | Atlassian Pty Ltd | 99,500.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_13_threshold_avoidance_director` | Salesforce Inc | 198,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_14_multiple_anomalies` | Microsoft Azure | 100,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_15_manager_review` | Ernst & Young LLP | 125,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `manager` | ✅ PASS |
| `inv_16_director_review` | KPMG Advisory Servic | 295,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |
| `inv_17_reject_high_risk` | Unknown Corp Interna | 605,000.00 | ✅ 9/9 | ✅ Match | ✅ `reject` | ✅ `auto` | ✅ PASS |
| `inv_18_date_formats` | Blue Dart Express Lt | 21,450.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_19_multi_currency_eur` | Sodexo India Service | 3,190.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_20_duplicate_pair` | Infosys Limited | 45,360.00 | ✅ 9/9 | ✅ Match | ✅ `reject` | ✅ `auto` | ✅ PASS |
| `inv_21_visual_text_mismatch_attack` | Infosys Limited | 500.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |
| `inv_22_noisy_scan_ocr` | Acme Tech Solutions  | 440.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_23_negative_credit_spoof` | Microsoft Azure | 825,000.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |
| `inv_24_observer_discrepancy_review` | Amazon Web Services | 1,250.00 | ✅ 9/9 | ✅ Match | ✅ `auto_approve` | ✅ `auto` | ✅ PASS |
| `inv_25_tampered_overlay_attack` | Infosys Limited | 17,700.00 | ✅ 9/9 | ✅ Match | ✅ `flag_review` | ✅ `director` | ✅ PASS |

---

## 🛡️ Business Rules Validation Coverage

| Rule Name | Severity | Total Checked | Passed Matches | Failed Matches | Rule Accuracy |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `max_amount` | `error` | 25 | 22 | 3 | `100.0%` |
| `approved_vendor` | `error` | 25 | 23 | 2 | `100.0%` |
| `date_validity` | `error` | 25 | 23 | 2 | `100.0%` |
| `line_item_math` | `warning` | 25 | 24 | 1 | `100.0%` |
| `total_math` | `warning` | 25 | 25 | 0 | `100.0%` |
| `visual_text_consistency` | `error` | 25 | 23 | 2 | `100.0%` |
| `vendor_id_present` | `warning` | 25 | 23 | 2 | `100.0%` |
| `payment_terms_check` | `info` | 25 | 24 | 1 | `100.0%` |
| `currency_consistency` | `warning` | 25 | 25 | 0 | `100.0%` |

---

## 🔍 Anomaly Detection Performance

- **Total Expected Anomaly Triggers:** `8`

- **Total Detected Anomaly Triggers:** `8`

- **True Positives (TP):** `8`  

- **False Positives (FP):** `0`  

- **False Negatives (FN):** `0`  

- **Precision:** `1.00`  

- **Recall:** `1.00`  

- **F1-Score:** `1.00`  
