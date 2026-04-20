-- ICU Sepsis Cohort — OMOP-based data product
-- Patients with sepsis ICD codes + a hospital visit + relevant lab measurements.
-- Built on top of simplified OMOP CDM views in the runtime materialization schema.
--
-- Sepsis ICD-10 codes used.
-- Runtime note: this dataset stores ICD codes without dots, so the filter
-- must use undotted forms. To broaden the demo cohort, include additional
-- sepsis/septicemia codes present in the runtime data across ICD-10 and ICD-9.
--   A419  — Sepsis, unspecified organism
--   A408  — Other streptococcal sepsis
--   A4102 — Sepsis due to MRSA
--   A4150 — Gram-negative sepsis, unspecified
--   A4150 — Gram-negative sepsis, unspecified
--   A4151 — Sepsis due to Escherichia coli
--   A4189 — Other specified sepsis
--   R6520 — Severe sepsis without septic shock
--   R6521 — Severe sepsis with septic shock
--   0380  — Streptococcal septicemia
--   0383  — Septicemia due to anaerobes
--   03842 — Septicemia due to E. coli
--   03843 — Septicemia due to pseudomonas
--   03849 — Other gram-negative septicemia
--   0388  — Other specified septicemias
--   0389  — Unspecified septicemia
--   78552 — Septic shock
--   99591 — Sepsis
--   99592 — Severe sepsis
--   99594 — Systemic inflammatory response syndrome due to infectious process with organ dysfunction
--
-- Lab measurements included (by MIMIC display name):
--   Creatinine, White Blood Cells, Lactate, Platelet Count

DROP MATERIALIZED VIEW IF EXISTS sof.icu_sepsis_cohort;
DROP VIEW IF EXISTS sof.icu_sepsis_cohort;

CREATE MATERIALIZED VIEW sof.icu_sepsis_cohort AS
SELECT
    p.person_id,
    p.person_source_value            AS mimic_subject_id,
    p.gender_source_value,
    p.birth_datetime,
    v.visit_occurrence_id,
    v.visit_source_value             AS hadm_id,
    v.visit_start_datetime,
    v.visit_end_datetime,
    v.admitted_from_source_value,
    v.discharge_to_source_value,
    c.condition_occurrence_id,
    c.condition_source_value         AS sepsis_icd_codes,
    c.condition_source_display       AS sepsis_diagnosis,
    m.measurement_id,
    m.measurement_source_value       AS lab_name,
    m.measurement_datetime,
    m.value_as_number                AS lab_value,
    m.unit_source_value              AS lab_unit,
    m.range_low,
    m.range_high
FROM sof.omopperson p
JOIN sof.omopvisitoccurrence v
    ON p.person_id = v.person_id
JOIN sof.omopconditionoccurrence c
    ON p.person_id = c.person_id
    AND v.visit_occurrence_id = c.visit_occurrence_id
    AND c.condition_source_value && ARRAY[
        'A419','A408','A4102','A4150','A4151','A4189','R6520','R6521',
        '0380','0383','03842','03843','03849','0388','0389','78552','99591','99592','99594'
    ]
LEFT JOIN sof.omopmeasurement m
    ON p.person_id = m.person_id
    AND m.measurement_source_value IN ('Creatinine','White Blood Cells','Lactate','Platelet Count')
    AND m.measurement_datetime::timestamptz
        BETWEEN v.visit_start_datetime::timestamptz
            AND COALESCE(v.visit_end_datetime::timestamptz, NOW());
