# sql-on-fhir-to-open-metadata

Reference implementation for showing how SQL-on-FHIR-derived assets can be imported into OpenMetadata with metadata enrichment, lineage, profiling, and semantic quality workflows.

This repo combines:

- Aidbox as the FHIR R4 server
- OpenMetadata as the metadata, lineage, profiling, and data-quality platform
- SQL-on-FHIR ViewDefinitions as the semantic layer between FHIR resources and analytical tables
- a Python bridge package, `fhir2om`, that reads ViewDefinitions and publishes enriched metadata into OpenMetadata

## What This Repo Contains

This repository has three main areas:

- local infrastructure and runtime scripts for the demo stack
- SQL-on-FHIR and OMOP-shaped ViewDefinitions plus downstream cohort SQL
- the `fhir2om` Python package that imports metadata, lineage, profiling, and quality context into OpenMetadata

## Top-Level Layout

### Runtime and Infra

- `docker-compose.yml`
  Podman/Docker-compatible service definitions for Aidbox, PostgreSQL, OpenMetadata, MySQL, and Elasticsearch.

- `start.sh`
  Starts the demo stack in dependency order and waits for service health.

- `stop.sh`
  Stops the stack and optionally the Podman machine.

### Aidbox and ViewDefinitions

- `viewdefinitions/`
  Clinical SQL-on-FHIR ViewDefinitions materialized into the `sof` schema.

- `viewdefinitions-e2e/`
  Isolated end-to-end test fixtures for `fhir2om`. These are loaded separately and materialized as PostgreSQL materialized views.

- `omop-viewdefinitions/`
  Simplified OMOP-shaped ViewDefinitions derived from FHIR resources.

- `omop/`
  SQL for the ICU sepsis cohort data product and OMOP-related assets.

- `load-viewdefinitions.sh`
  Loads the SQL-on-FHIR ViewDefinitions into Aidbox.

- `load-viewdefinitions-e2e.sh`
  Loads the isolated e2e fixture ViewDefinitions and materializes them as `materialized-view`.

- `load-omop-viewdefinitions.sh`
  Loads the OMOP-shaped ViewDefinitions into Aidbox.

- `zrc/`
  Aidbox zen configuration.

- `zen-packages/`
  Aidbox zen package assets.

- `zen-package.edn`
  Zen package descriptor.

## The `fhir2om` Package

The `fhir2om` package is the metadata bridge between Aidbox/FHIR and OpenMetadata.

It does five kinds of work:

- creates or updates OpenMetadata services
- crawls PostgreSQL objects into OpenMetadata
- enriches OpenMetadata tables and columns from FHIR ViewDefinitions
- creates table lineage, column lineage, and downstream data-product lineage
- generates, applies, validates, and runs semantic quality and profiling workflows

### Package Layout

- `fhir2om/app_config.py`
  Configuration models and YAML loading.

- `fhir2om/clients.py`
  FHIR and OpenMetadata client helpers.

- `fhir2om/commands.py`
  Stable command import surface used by the CLI.

- `fhir2om/cli.py`
  Click CLI definition.

- `fhir2om/fhir2om.py`
  Script entrypoint wrapper.

- `fhir2om/viewdefs/`
  ViewDefinition parsing and enrichment helpers.

- `fhir2om/workflows/`
  Workflow implementations and workflow-support modules.

- `fhir2om/tests/`
  Lightweight unit tests for package helpers and CLI behavior.

- `fhir2om/config.yaml`
  Runtime config for FHIR, OpenMetadata, profiling, and schema mappings.

- `fhir2om/requirements.txt`
  Python dependency list for the package.

### Workflow Modules

- `fhir2om/workflows/core.py`
  `setup` and `crawl`

- `fhir2om/workflows/metadata.py`
  `enrich` and `lineage`

- `fhir2om/workflows/data_product.py`
  `omop` and `data-product`

- `fhir2om/workflows/profiling.py`
  `profile-config`, `profile-validate`, and `profile-run`

- `fhir2om/workflows/quality.py`
  `quality-plan`, `quality-apply`, `quality-validate`, and `quality-run`

- `fhir2om/workflows/column_lineage.py`
  Column-level lineage derivation support

- `fhir2om/workflows/sql_lineage.py`
  SQL-based lineage support for the cohort/data-product flow

- `fhir2om/workflows/profiling_support.py`
  Profiling target resolution, config generation, and validation artifact support

## Running the Package

Install dependencies from the `fhir2om` folder:

```bash
cd fhir2om
pip install -r requirements.txt
```

Run the CLI using either entrypoint:

```bash
python fhir2om.py --help
python -m fhir2om.cli --help
```

Main commands:

```bash
python fhir2om.py setup
python fhir2om.py crawl
python fhir2om.py enrich
python fhir2om.py lineage
python fhir2om.py all
python fhir2om.py omop
python fhir2om.py data-product
python fhir2om.py quality-plan
python fhir2om.py quality-apply
python fhir2om.py quality-validate
python fhir2om.py quality-run
python fhir2om.py profile-config
python fhir2om.py profile-validate
python fhir2om.py profile-run
```

Composite opt-in runs:

```bash
python fhir2om.py all --with-profile --filter-id pt-demographics
python fhir2om.py all --with-quality --filter-id lab-results
```

## Typical Local Flow

### 1. Start Infrastructure

```bash
./start.sh
```

### 2. Load ViewDefinitions

```bash
./load-viewdefinitions.sh
./load-omop-viewdefinitions.sh
```

### 3. Import Metadata into OpenMetadata

```bash
cd fhir2om
python fhir2om.py all
```

### 4. Create the OMOP-Based Data Product

```bash
python fhir2om.py data-product
```

### 5. Run Quality or Profiling on Explicit Targets

```bash
python fhir2om.py quality-plan --filter-id icu-stays --filter-id lab-results
python fhir2om.py quality-apply --filter-id icu-stays --filter-id lab-results
python fhir2om.py quality-validate --filter-id icu-stays --filter-id lab-results
python fhir2om.py quality-run --filter-id lab-results
python fhir2om.py profile-config
python fhir2om.py profile-validate
python fhir2om.py profile-run --filter-id pt-demographics
```

You can also combine the core metadata flow with semantic quality execution in one filtered run:

```bash
python fhir2om.py all --with-quality --filter-id lab-results
```

## Notes

- `fhir2om/config.yaml` contains demo-oriented local credentials and connection defaults intended for a local environment.
- The current runtime mapping uses `sof` for both the SQL-on-FHIR schema and the current OMOP runtime workaround.
- Generated profiling YAML files may contain a live OpenMetadata JWT token and should be treated as local runtime artifacts.
- Generated semantic quality and profiling artifacts are intentionally ignored in this repo and are not checked into version control.
- The isolated `viewdefinitions-e2e/` fixtures are intended for package validation; their loader explicitly calls `$materialize` with `type=materialized-view`, while the main checked-in demo ViewDefinitions remain on the regular `view` path.
