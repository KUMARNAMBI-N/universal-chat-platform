# Module 4 — Internal CRM Database Schema & Migrations

## 1. Migration History

- Base Phase 2C migration: `20260104_0006_phase2c_internal_crm.py`
- Complete Module 4 migration: `20260108_0012_module4_complete_internal_crm.py` (revises `20260107_0011`, fully reversible `upgrade()` / `downgrade()`).

## 2. Extended Core Tables (`erp` schema)

- `erp.prospects`: `parent_prospect_id` (self-FK), `account_tier`, `annual_revenue`, `tax_id`, `registration_number`, `billing_address`, `shipping_address`, `social_profiles`, `tags`, `custom_fields`, `merged_into_prospect_id`.
- `erp.contacts`: `role_label`, `decision_authority`, `additional_phones`, `additional_emails`, `social_profiles`, `tags`, `custom_fields`, `sensitive_metadata`, `merged_into_contact_id`.
- `erp.sales_pipelines`: `owner_employee_id`, `visibility_scope`.
- `erp.sales_pipeline_stages`: `required_fields`, `entry_rules`, `exit_rules`, `rotten_after_days`.
- `erp.opportunities`: `territory_id`, `sales_team_id`, `forecast_category`, `last_activity_at`, `stage_entered_at`, `merged_into_opportunity_id`.
- `erp.opportunity_stage_history`: `duration_seconds`.
- `erp.leads`: `campaign_id`, `territory_id`, `score`, `grade`, `first_response_at`, `disqualification_reason`, `lost_reason`, `capture_channel`, `merged_into_lead_id`.
- `erp.activities`: `duration_minutes`, `participants_json`, `recurrence_rule`, `reminder_at`, `delegated_from_employee_id`, `external_calendar_event_id`.

## 3. New Module 4 Tables (`erp` schema)

| Category | Tables |
| --- | --- |
| Accounts & Contacts | `erp.crm_account_team_members`, `erp.crm_account_notes`, `erp.crm_contact_relationships` |
| Scoring & Assignment | `erp.crm_scoring_rules`, `erp.crm_lead_score_history`, `erp.crm_assignment_rules` |
| Campaigns & Attribution | `erp.crm_campaigns`, `erp.crm_campaign_members`, `erp.crm_campaign_attributions` |
| Territories & Teams | `erp.crm_territories`, `erp.crm_territory_assignments`, `erp.crm_sales_teams`, `erp.crm_sales_team_members` |
| Opportunities & FX | `erp.crm_opportunity_line_items`, `erp.crm_opportunity_commercial_links`, `erp.crm_opportunity_splits`, `erp.crm_opportunity_close_date_history`, `erp.crm_exchange_rates` |
| Comms & Calendar | `erp.crm_email_templates`, `erp.crm_email_messages`, `erp.crm_suppression_list`, `erp.crm_calendar_connections`, `erp.crm_calendar_events` |
| Revenue & Forecasting | `erp.crm_sales_targets`, `erp.crm_forecast_snapshots`, `erp.crm_commission_plans`, `erp.crm_commission_periods`, `erp.crm_commission_calculations` |
| Automation & Data | `erp.crm_sales_sequences`, `erp.crm_sequence_steps`, `erp.crm_sequence_enrollments`, `erp.crm_automation_rules`, `erp.crm_automation_execution_logs`, `erp.crm_import_export_jobs` |

## 4. Database-Enforced Integrity

- **Hierarchy Cycle Triggers**: `trg_prevent_prospect_hierarchy_cycle` on `erp.prospects` and `trg_prevent_territory_hierarchy_cycle` on `erp.crm_territories` walk ancestors with `FOR UPDATE` in PostgreSQL to reject circular parent chains even under concurrent transactions.
- **Check Constraints**: Non-self parent/merge checks, non-negative scores/budgets, valid split percentages (`0 < split_percent <= 100`), positive FX rates, and valid calendar start/end ordering.
- **FORCE ROW LEVEL SECURITY**: Enabled on internal CRM tables with `internal_crm_plane_isolation` policy (`current_setting('app.scope', true) = 'internal'`).

