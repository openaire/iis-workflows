# Metadata extraction — Oozie → Airflow/Spark 4 migration

This directory holds the Airflow workflow definitions replacing the metadata extraction (and
cache builder) Oozie workflows so that they can run in the new Kubernetes environment on Spark 4.

## Deliverables

### Java Spark jobs (in the `iis` repository)

| New class | Replaces | Notes |
|---|---|---|
| `eu.dnetlib.iis.wf.metadataextraction.MetadataExtractorJob` | `MetadataExtractorMapper` (MapReduce) + the `metadataextraction/core` Oozie workflow | PDF metadata extraction via Grobid or embedded CERMINE; writes `meta`/`fault`/`transientfault` datastores and `import.metadataExtraction.processed.*` report entries. Exposes `extract(...)`/`emptyResult(...)` reused in-process. |
| `eu.dnetlib.iis.wf.metadataextraction.cache.MetadataExtractionCacheChainJob` | `cache/chain` + `cache/create` + `cache/update` Oozie workflows | Cache management (skip-extracted, cache id, lock, create/update, union of returned meta, fault handling) offloaded into Spark, using `CacheStorageUtils`/`CacheMetadataManagingProcess`/`LockManagerUtils` — the same pattern as `CachedWebCrawlerJob`. |
| `eu.dnetlib.iis.wf.importer.content.DocumentContentUrlBasedImporterJob` | `importer/content` (MapReduce `DocumentContentUrlBasedImporterMapper`) | Object-store content retrieval (`DocumentContentUrl` → `DocumentContent`). Reuses `ObjectStoreContentProviderUtils`/`ContentRetrievalContext`. |
| `eu.dnetlib.iis.wf.importer.content.DocumentContentUrlDedupJob` | `content_url/dedup` PIG `dedup.pig` | Deduplicates by `(id, contentChecksum)`. |
| `eu.dnetlib.iis.wf.importer.content.DocumentContentUrlDispatcherJob` | `content_url/chain` MapReduce `DocumentContentUrlDispatcher` | Mime-type based dispatch to `pdf`/`html`/`xmlpmc`/`wos` ports + per-type report entries. |

Already ported Spark jobs are **reused as-is**: `ChecksumPreprocessingJob`,
`SkipExtractedWithoutMetaJob` (standalone variant, unchanged), `UnionJob`,
`ChecksumMetaPostprocessingJob`, `ChecksumFaultPostprocessingJob`, `IdReplacerJob`,
`ExistenceFilterJob`, `HiveBasedDocumentContentUrlImporterJob`.

### Content is imported only for the not-yet-cached subset

Oozie runs `transformer_metadataextraction_skip_extracted` on the preprocessed content **urls** and
only then calls `prefetched` (= `importer_content` + `metadata_extractor`) on that reduced input.
This matters a lot: the object store holds tens of millions of PDFs, so importing bytes of already
cached documents would dominate run time and S3 traffic.

Instead of recreating that as extra Airflow tasks, the whole sequence lives in
`MetadataExtractionCacheChainJob`, which is the job that already owned the cache lookup:

```
import_content_url → preprocessing → metadataextraction_cached → build_report
                                          └ drop cached ids
                                          └ import PDF bytes (subset only, in-process)
                                          └ extract (Grobid) + update cache
```

Pipeline inside the job:

1. read the preprocessed `DocumentContentUrl` datastore (`-input`),
2. drop the ids already present in the cache (the `skip_extracted_without_meta` logic, cache id
   resolved via `CacheMetadataManagingProcess` — the Oozie `get-existing-cache-id` action is gone),
3. if `-activeMetadataExtraction=true`, fetch the PDF bytes **in-process** for the remaining urls by
   calling `DocumentContentUrlBasedImporterJob.importContent(...)` — the importer is reused as a
   library, exactly like `MetadataExtractorJob.extract(...)`, so nothing is duplicated,
4. extract and update the cache; the importer's `import.contents.pdf.*` counters are emitted from
   the same job so `report.json` keeps those entries.

Consequences worth knowing:

* no intermediate datastore is written for either the filtered urls or the imported content (the old
  design materialised ~400 GB of `DocumentContent` for a micro run);
* a retried task re-downloads its partition's PDFs (there is nothing persisted to reuse) — cheap
  relative to the Grobid call it accompanies, and a net win versus importing everything up front;
* `DocumentContentUrlBasedImporterJob` is still a standalone job (own `main`) and is still used as
  such elsewhere.

### `identify_by_checksum` only looks ids up

That workflow never extracts (`-activeMetadataExtraction=false`), so it never updates the cache and
never needs the PDF bytes: the job simply returns the cached metadata for the input ids. Its
`importer_content` step was removed and no Grobid or content-retrieval parameters are passed — the
job falls back to its built-in defaults. With no Grobid call there is no reason to pin executors, so
that DAG also drops the `grobid_spark_conf`/`grobid_dynamic_allocation` variant and uses the shared
`spark_conf`.

Result: `preprocessing → metadataextraction_cached → postprocessing-{meta,fault}`.

### Airflow DAGs (in this repository)

| DAG | Replaces | Must stay Airflow |
|---|---|---|
| `import/spark_content_url_chain_dag.py` (`spark_content_url_chain`) | `importer/content_url/chain` | yes — reused by many IIS workflows |
| `metadataextraction/spark_metadataextraction_cache_identify_by_checksum_dag.py` | `metadataextraction/cache/identify_by_checksum` | yes — top level workflow |
| `metadataextraction/spark_metadataextraction_cache_builder_dag.py` | `metadataextraction/cache/builder` | yes — top level workflow |

## Approach: 1-to-1 mapping vs. simplification

Per the task description the choice should be driven by **reusability** and the **existence of
already-utilised Airflow workflows**. Both factors were applied:

* The three workflows explicitly listed as reusable remain **Airflow DAGs** and are called rather
  than duplicated: `identify_by_checksum`, `cache/builder` and `importer/content_url/chain`
  (the latter triggered via `TriggerDagRunOperator` so it can be reused by other workflows).
* Everything else that was **not** reusable and only existed for the sake of Oozie's cumbersome
  conditional transitions was **offloaded into Spark** — most notably the whole cache hierarchy
  (`cache/chain` + `cache/create` + `cache/update`) with its lock and cache-id management
  utility actions. This removes ZooKeeper/HDFS lock actions, the `check_input_isempty` +
  `decision` pairs and the `cache_create`/`cache_update` duplication from the workflow layer,
  exactly as suggested by the `CachedWebCrawlerJob` precedent.
* For Oozie sub-workflows that effectively covered **a single action** (rule of thumb from the
  task description), no Airflow wrapper was created — the corresponding Spark job is called
  directly from the parent DAG (e.g. `transformers_idreplacer`, `transformers_common_existencefilter`,
  `content_url/dedup`, `postprocessing-meta`/`-fault`).

## Notable simplifications / deviations

* **Emptiness checks** (`check_input_isempty` / `generate-empty-output`): handled inside
  `MetadataExtractionCacheChainJob`, which writes empty `meta`/`fault` datastores for empty input.
  The outcome is identical to the Oozie branching, without any Airflow branch.
* **Schema generation** (`AvroSchemaGenerator` Oozie actions): unnecessary in Spark — schemas are
  compile-time constants.
* **`ReportGenerator` / `PigCountersReportGenerator` / `OozieTimeReportGenerator`**: replaced by
  writing `ReportEntry` Avro datastores directly from the Spark jobs (established convention),
  which are then merged by `ReportMerger`.
* **`PigCountersReportGenerator` counters** for the PIG-ported transformers
  (`skip_extracted.fromCache.docMetadata`) are emitted directly by the cache chain job as
  `<prefix>.fromCache.docMetadata` report entries.
* **`OozieTimeReportGenerator`** (execution-time reports based on the Oozie service) has no
  equivalent — task durations are available natively from Airflow.
* **Report builder output path**: the merged `report.json` is written to
  `{workingDir}/report_builder/report.json` (instead of `{workingDir}/report/working_dir/report.json`)
  so that it is not picked up as a partial-report subdirectory on reruns. The report *builder*
  workflow is otherwise ported 1-to-1 via `ProcessWrapper` + `ReportMerger`, launched with
  `java_action` (i.e. `RunJavaSparkJob` on the Spark driver) instead of a bespoke
  `KubernetesPodOperator` + shell script: the uber JAR is resolved and put on the classpath like
  for any Spark task, and the Hadoop configuration comes from the environment. `ProcessWrapper`
  is still required because `ReportMerger` implements `eu.dnetlib.iis.common.java.Process` and has
  no `main`; it maps the Oozie-style `-I<port>=`/`-O<port>=` arguments onto the process ports.
* **`remove_sideproducts` / `init-workingDir`**: left to cluster housekeeping (working-directory
  retention) rather than modelled as Airflow steps.
* **`transientfault`**: written by `MetadataExtractorJob` for analysis only and never persisted in
  cache, matching the original behaviour.
* **Cache layout**: the cache is stored via `CacheStorageUtils` using the standard
  `<cache_location>/<cache_id>/{data,fault}` layout (with `meta.json` holding the current cache id)
  instead of the Oozie-specific `<cache_location>/<cache_id>/{meta,fault}` naming. Since the
  metadata extraction cache is (re)created in the k8s environment this is a non-breaking change and
  makes the cache consistent with the other cached IIS jobs.

### TEMPORARY: `skip_import_content_url` (testing aid)

The hive-based content url import (`import_content_url` → `spark_content_url_chain`) is the slowest
and most expensive step of the builder chain, which makes end-to-end testing painful. The builder
DAG therefore accepts:

| Param | Default | Effect |
|---|---|---|
| `skip_import_content_url` | `False` | `True` → do not trigger `spark_content_url_chain`; reuse the datastores already under `{workingDir}/import_content_url/imported` |

Wiring: `decide_import_content_url` (BranchPythonOperator) selects either `import_content_url` or
`skip_import_content_url`; both converge on `content_urls_ready` (`trigger_rule="none_failed"`),
which feeds `preprocessing`. The Skip/join pair exists because a `BranchPythonOperator` may only
select its own direct children — pointing the branch straight at `preprocessing` would skip it
whenever the other branch was taken.

**Remove this switch (param + `_decide_import_content_url` + the three tasks) once the port is
validated**; a production run must always re-import the content urls.

## Oozie → Airflow data-flow audit

Every port/wire is checked against the `<value>` expressions of the original Oozie actions (not
against intuition about the pipeline order). Re-verify with
`grep -n '<name>\|<value>' <oozie_app>/workflow.xml` whenever a DAG changes.

### `identify_by_checksum`

| Oozie action / property | Oozie `<value>` | Airflow |
|---|---|---|
| `preprocessing.input` | `${input}` | `params.input` |
| `preprocessing.output` | `${workingDir}/preprocessing/output` | `preprocessed` |
| `metadataextraction_cached.input` | `${workingDir}/preprocessing/output` | `preprocessed` |
| `metadataextraction_cached.output_root` | `${workingDir}/metadataextraction_cached/out` | `cache_out` |
| `postprocessing-meta.input_document_content_url` | `${input}` | `params.input` |
| `postprocessing-meta.input_extracted_document_metadata` | `.../metadataextraction_cached/out/${output_name_meta}` | `cache_out/meta` |
| `postprocessing-meta.output` | `${output_root}/${output_name_meta}` | `params.output_root/meta` |
| `postprocessing-fault.input_document_content_url` | `${input}` | `params.input` |
| `postprocessing-fault.input_fault` | `.../metadataextraction_cached/out/${output_name_fault}` | `cache_out/fault` |
| `postprocessing-fault.output` | `${output_root}/${output_name_fault}` | `params.output_root/fault` |

> **Regression caught here:** both postprocessing steps were originally wired to the *preprocessed*
> datastore instead of `${input}`. `ChecksumMeta/FaultPostprocessingJob` build
> `contentChecksum -> id`; after `ChecksumPreprocessingJob` the `id` field *is* the checksum, so the
> inner join still matched and the job silently wrote checksums instead of the OA+ identifiers — no
> error, wrong data. Type-correct, runs fine, only a value-level diff catches it.

### `cache/builder`

| Oozie action / property | Oozie `<value>` | Airflow |
|---|---|---|
| `import_content_url.workingDir` | `${workingDir}/import_content_url/working_dir` | same |
| `import_content_url.output_root` | `${workingDir}/import_content_url/imported` | `imported_root` |
| `import_content_url.mimetypes_html` | `text/html` | `mimetypes_html` default |
| `import_content_url.mimetypes_wos` | `file::WoS` | `mimetypes_wos` default |
| `import_content_url.output_name_pdf` / `_xml_pmc` | `pdf` / `xmlpmc` | same |
| `import_content_url.output_report_root_path` | `${workingDir}/report` | `report_root` |
| `preprocessing.input` | `${workingDir}/import_content_url/imported/${import_mode}` | `imported_root` + the `import_mode` derived from `extraction_mode` (`pdf`│`xmlpmc`) |
| `preprocessing.output` | `${workingDir}/preprocessing/output` | `preprocessed_out` |
| `skip_extracted.input_document_content` | `${workingDir}/preprocessing/output` | in-process: `toBeProcessedUrls` derived from `preprocessed_out` |
| `skip_extracted.input_document_meta` | `${cache_location}/${cache_id}/meta` | in-process: `CacheStorageUtils.getRddOrEmpty(..., CacheRecordType.data, ...)` |
| `skip_extracted.output_document_content` | `.../tobeprocessed_content` | in-memory (no materialization — documented deviation) |
| `cache_update.input` | `.../tobeprocessed_content` | the same in-memory RDD |
| `cache_update.output_root` | `${workingDir}/metadata_extractor/output_root` | `cache_out` |
| `cache_update.output_report_root_path` | `${workingDir}/report` | `report_root` |
| `cache_update.excluded_ids` | `${metadataextraction_excluded_checksums}` | `metadataextraction_excluded_checksums` |
| `cache_create.input` (no cache) | `${workingDir}/preprocessing/output` (all) | empty cache ⇒ nothing filtered |
| `build-report` | `-I${workingDir}/report -O${workingDir}/report/working_dir/report.json` | `-I .../report -O .../report_builder/report.json` — **deliberate deviation** (see below) |

Deviations are limited to the two listed above plus the absorbed `check_input_isempty` /
`cache_create`-vs-`cache_update` branching.

## Execution modes: `pdf` vs `pmc` (`extraction_mode`)

The Oozie workflows chose the extraction chain with `metadata_extractor_app_name` and then relied on
a block of `job.properties` overrides for everything else, which had to be uncommented together:

```properties
#ingestpmc cache related
#metadata_extractor_app_name=ingest_pmc_metadata
#import_mode=xmlpmc
#cache_report_relative_path=import_ingestpmc_cache
#cache_report_properties_prefix=import.ingestPmc
#cache_location=/user/dnet.production/iis/cache/ingestpmc
#max_file_size_mb=2
```

Keeping those as independent Airflow params let a run end up half-PMC (JATS records in the PDF
cache, PDF report keys over PMC counters, `xmlpmc` urls fed to Grobid). Instead
**`extraction_mode` decides everything intrinsic to the mode**, derived in `../extraction_modes.py`
(the single source of truth for both cache DAGs), while storage locations stay explicit:

| Derived value | `pdf` (default) | `pmc` |
|---|---|---|
| content url subdirectory (`preprocessing` input) | `pdf` | `xmlpmc` |
| content retrieval counters | `import.contents.pdf.*` | `import.contents.jats.*` |
| cache report path / key prefix | `import_metadataextraction_cache` / `import.metadataExtraction` | `import_ingestpmc_cache` / `import.ingestPmc` |
| extraction report path / key prefix | `import_metadataextraction` / `import.metadataExtraction` | `import_ingestpmc` / `import.ingestPmc` |
| `-maxFileSizeMb` | `100` | `2` |
| chain run by `MetadataExtractionCacheChainJob` | content retrieval → Grobid (`metadata_extractor`) | plaintext import → JATS ingest → schema transformer (`ingest_pmc_metadata`) |

What is **not** derived, and why:

* `cache_location` stays a plain run parameter — and now has **no default**. The two caches are
  unrelated HDFS locations (`/user/dnet.production/iis/cache/metadataextraction` vs
  `.../cache/ingestpmc`), not one nested in the other, so deriving one from the other would encode
  a relation that does not exist. With no default, switching the mode cannot silently reuse the
  previous mode's cache: an empty value aborts the run in the `validate_params` entry task
  (`AirflowException` naming both production paths) before any Spark job starts.

So the rule is a single one: **the mode decides identities (parser, counters, report names), the
run decides storage locations** (`cache_location`, `workingDir`, `input`).

* `pdf` is byte-identical to the pre-PMC behaviour (same report names, report keys and size limit),
  so an existing PDF cache keeps being reused — pass it as `cache_location` as before.
* `max_file_size_mb` is the only preset that can still be overridden per run; leave it empty to get
  the mode default. The 2 MB PMC cap is inherited from Oozie, where the PMC parser was memory
  hungry.
* `identify_by_checksum` needs no second switch: extraction is disabled there
  (`-activeMetadataExtraction=false`), so the mode only selects how the cache report is named — the
  cache itself is still given explicitly via `cache_location`.
* PMC runs still need their own `workingDir` (and their own `input` for `identify_by_checksum`).
* Removed params: `import_mode`, `cache_report_relative_path`, `cache_report_properties_prefix`.
  A saved run conf that still carries them is ignored, so drop them when re-running an old
  configuration; `cache_location` keeps its name but must now be filled in explicitly.

Internally `MetadataExtractionCacheChainJob` switches on `-extractionMode` and reuses the existing
jobs as libraries: `DocumentTextUrlBasedImporterJob` (JATS bytes) → `PmcMetadataIngesterJob`
(the `ingest/pmc/metadata` MapReduce mapper, incl. its fault contract) →
`PmcMetadataTransformerJob`. Both paths converge on `ExtractedDocumentMetadata` + `Fault`, so cache
lookup, cache update and output writing stay shared.

## Report counters are computed from job results, not accumulators

The counters merged into `report.json` have to be exact, and Spark accumulators updated inside a
`mapPartitions` transformation are not: every task **retry** re-applies its increments. That is not a
theoretical concern here, because these counters mostly measure failures (dead links, timeouts,
throttling) — exactly the situations that cause retries. None of these jobs uses accumulators for
reporting any more.

* **Extraction and JATS ingestion** (`MetadataExtractorJob`, `PmcMetadataIngesterJob`): the counters
  are the *result* of one job. `records.mapPartitions(...countPerPartition).collect()` returns one
  counter object per partition, summed on the driver; a failed task contributes nothing and only the
  successful attempt counts. That pass is the one that materializes the `DISK_ONLY` persistence, so
  it replaces the `count()` scans the earlier implementation needed rather than adding a pass.
  `INVALID_PDF_HEADER` is carried as a flag on the record instead of a counter.
* **Content retrieval** (`DocumentContentUrlBasedImporterJob`, `DocumentTextUrlBasedImporterJob`):
  the outcome travels as data — one `RetrievedContent` / `RetrievedText` per input url, carrying a
  `RetrievalOutcome` (`CORRECT`, `SIZE_INVALID`, `SIZE_EXCEEDED`, `UNAVAILABLE`) instead of the
  record being dropped and a global incremented. Retrieval and extraction/ingestion are both narrow
  `mapPartitions`, so they run in the same stage: the consumer counts the outcomes in the pass it
  already performs and reports them through a trailer record per partition. The content bytes are
  therefore never persisted and never downloaded twice.
* **Content url dispatch** (`DocumentContentUrlDispatcherJob`, in `spark_content_url_chain`): the
  per-port counters are the result of one `mapPartitions → collect` pass that returns one map of
  counts per partition, merged on the driver — the same single pass the accumulator version needed,
  but guaranteed to match the records actually written to each port.
* The standalone `main()` of the content importer writes no report: it has a single action (the
  save), so there is no way to derive the counters without downloading everything again. No DAG
  invokes it — the cache chain job uses the retrieval in-process.

## Not covered by this migration

The following Oozie workflows referenced by the metadata extraction hierarchy are **not** part of
this change:

* `eu/dnetlib/iis/wf/transformers/metadataextraction/documenttext/oozie_app`.

The PMC counterparts (`eu/dnetlib/iis/wf/ingest/pmc/prefetched/oozie_app` and
`eu/dnetlib/iis/wf/ingest/pmc/metadata/oozie_app`, i.e. `importer/plaintext` +
`ingest/pmc/metadata` + `transformers/ingest/pmc/metadata`) **are** covered: they are folded into
`MetadataExtractionCacheChainJob` and selected with `extraction_mode=pmc` — see
[Execution modes](#execution-modes-pdf-vs-pmc-extraction_mode).

## Parameter conventions

All Spark tasks share the established conventions of this repository:

* `JAR_*` — per-module uber (shaded) JAR URL; `SPARK_IMAGE` — spark 4 image;
  `HADOOP_USER_NAME` — propagated to driver/executor via `spark.*Env.HADOOP_USER_NAME`.
* `$UNDEFINED$` is the sentinel for an unbounded/undefined value, matching the Oozie convention.
* Cache handling relies on `-cacheRootDir` + `-lockManagerFactoryClassName`
  (`HadoopFsLockManagerFactory` requires no external coordination service; use
  `ZookeeperLockManagerFactory` only for legacy Hadoop HA clusters). `cache_location` is a required
  parameter with **no default**: the PDF and PMC caches are unrelated HDFS locations, so the run has
  to state which one it means (empty → `validate_params` aborts before any Spark job starts).
* `sparkExecutorCores` (default `4`) is set explicitly on every DAG in the chain (builder,
  `identify_by_checksum`, `spark_content_url_chain`). The Kubernetes environment runs with 24
  cores per executor, which leaves each concurrent task far too little heap — this caused the
  `IdReplacerJob` shuffle-writer `OutOfMemoryError`. 4 mirrors the Hadoop cluster where the
  workflow previously succeeded.
* `sparkDriverMemory` and `sparkExecutorMemory` default to `7g` on the same DAGs, matching the
  Hadoop cluster driver/executor memory (7g executor with 4 cores ≈ 1.75g per task).

### Bounding Grobid concurrency (`grobidSparkExecutorInstances`)

`MetadataExtractionCacheChainJob` calls the external Grobid service once per document, so the load
it generates is proportional to the number of Spark tasks running concurrently. One param pins that
number down (same mechanism as `crossref/mute_citations_parsing_and_export.py`):

| Param | Default | Effect |
|---|---|---|
| `grobidSparkExecutorInstances` | `8` | fixed `spark.executor.instances` for that task |
| `sparkExecutorCores` | `4` | concurrent tasks per executor |

In-flight Grobid requests ≈ `grobidSparkExecutorInstances × sparkExecutorCores` = **32** by default.

There is deliberately **no** switch for dynamic allocation. Capping is the entire purpose of this
config, so enabling dynamic allocation would silently reintroduce the unbounded fan-out it guards
against. Both `spark.executor.instances` and the CRD's `spec.dynamicAllocation` are therefore emitted
with a fixed, non-tunable shape (`enabled: false`).

**The guard is applied to `metadataextraction_cached` only** — it is the single task in these DAGs
that reaches Grobid. `preprocessing`, the content import (embedded in that same job) and the
`postprocessing-*` tasks do pure HDFS/object-store work, so they keep the environment's default
dynamic allocation and are not throttled (`spark_extra_conf=spark_conf`); the pinned variant is
`grobid_spark_conf` / `grobid_dynamic_allocation`.

In `identify_by_checksum` the task runs with `-activeMetadataExtraction false`, so no Grobid calls
happen there at all and the guard is dormant. It is still attached to that task so that enabling
extraction later cannot silently reintroduce unlimited concurrency.

Both `metadataextraction_cached` tasks pass `dynamic_allocation={...}` to `generate_spark_operator`,
because the `SparkApplication` CRD exposes dynamic allocation as a first-class
`spec.dynamicAllocation` field whose properties **override** `sparkConf`, and the operator's
defaulting webhook enables it (with its own `maxExecutors`, currently 14) whenever the field is
absent. Without the explicit field the executor count is not controllable — with 24 cores per
executor that meant up to ~336 concurrent Grobid requests.

`dag_utils.merge_dicts` gives the earlier dict precedence, so these values win over the
`spark_template` Airflow Variable. To reduce Grobid load further, lower
`grobidSparkExecutorInstances` (or `sparkExecutorCores`) when triggering the DAG; no code change
needed.

## Object store (S3) content retrieval

`importer_content` downloads the PDFs referenced by `s3://…` content URLs, so it needs the object
store endpoint and credentials. Both DAGs default to the values shipped with the original Oozie
`cache/builder/job.properties`:

| Param | Default | Job flag |
|---|---|---|
| `objectstore_s3_endpoint` | `s3.icm.edu.pl` | `-objectstoreS3Endpoint` |
| `objectstore_s3_keystore_location` | `jceks://hdfs/user/marek.horst/secrets/s3keyfile.jceks` | `-objectstoreS3KeystoreLocation` |

`objectstore_s3_keystore_location` becomes `hadoop.security.credential.provider.path`; the provider
must expose the `fs.s3a.access.key` / `fs.s3a.secret.key` entries (see
`HadoopBasedS3CredentialsProvider`). When they are not found the client **falls back to anonymous
credentials**, which is why a broken keystore path shows up as every content being counted in
`import.contents.pdf.invalid.unavailable` rather than as a hard failure.

Note the keystore lives in the `marek.horst` HDFS home, matching the `HADOOP_USER_NAME` default.

Because `ContentRetrievalContext` is created **inside the Spark task** with a fresh Hadoop
`Configuration`, `DocumentContentUrlBasedImporterJob` copies the driver's Hadoop configuration into
the job params and replays it there. Without that, `jceks://hdfs/…` would be resolved against the
local filesystem (`fs.defaultFS` unset in the task JVM) and the credentials would silently be
dropped.

## Optional content-url transformations (`input_id_mapping` / `input_id`)

These two parameters are *not* declared by the Oozie `cache/builder` workflow itself — they were
forwarded from the parent (primary) workflow via `<propagate-configuration/>` into the
`import_content_url` sub-workflow, which is consumed by the `importer/content_url/chain` workflow.
In the Airflow port they are declared on the **builder** DAG and forwarded to the
`spark_content_url_chain` DAG through `TriggerDagRunOperator.conf`:

| Parameter | Consumed by | Spark job | Datastore |
|---|---|---|---|
| `input_id_mapping` | `transformers_idreplacer` | `IdReplacerJob` (`-inputIdMapping`) | `eu.dnetlib.iis.common.schemas.IdentifierMapping` |
| `input_id` | `transformers_common_existencefilter` | `ExistenceFilterJob` (`-inputExistentId`) | `eu.dnetlib.iis.common.schemas.Identifier` |

Both default to `$UNDEFINED$`; when left undefined the corresponding step is skipped
(`BranchPythonOperator` decisions in `spark_content_url_chain`), exactly as in Oozie.

To provide them, override the params when triggering the builder DAG, e.g.:

```json
{
  "input_id_mapping": "hdfs://nameservice1/user/dnet.production/iis/working_dirs/primary/id_mapping",
  "input_id": "hdfs://nameservice1/user/dnet.production/iis/working_dirs/primary/existent_id"
}
```

Note the mapping direction: **`input_id_mapping` belongs to the id-replacer** and
**`input_id` belongs to the existence filter** (the description in the original task statement had
them the other way round).

## Building the uber JARs (`JAR_*` params)

Every module referenced by a `JAR_*` param declares a `shade-uber-jar` Maven profile (the same
profile that already existed in `iis-wf-transformers`), producing a `*-uber.jar` attached with the
`uber` classifier:

```bash
cd ~/iis
mvn package -Pshade-uber-jar -Dmaven.test.skip=true \
  -pl iis-wf/iis-wf-import,iis-wf/iis-wf-transformers,iis-wf/iis-wf-metadataextraction,iis-wf/iis-wf-report
```

Artifacts:

| Module | `JAR_*` param | Artifact |
|---|---|---|
| `iis-wf-import` | `JAR_IMPORT` | `iis-wf-import-<version>-uber.jar` |
| `iis-wf-transformers` | `JAR_TRANSFORMERS` | `iis-wf-transformers-<version>-uber.jar` |
| `iis-wf-metadataextraction` | `JAR_METADATAEXTRACTION` | `iis-wf-metadataextraction-<version>-uber.jar` |
| `iis-wf-report` | `JAR_REPORT` | `iis-wf-report-<version>-uber.jar` |

`spark`/`hadoop` dependencies are `provided`, so they are intentionally **not** bundled — the Spark
image supplies them. With `shadedArtifactAttached=true`, `mvn install`/`deploy` publishes the uber
artifact automatically.

The shade profiles also apply size filters for the AWS SDK v2 stack:

* `models/*.json` (AWS SDK v2 service models, ~0.5 GB raw)
* `software.amazon.awssdk:*` (~0.6 GB jar)
* `software.amazon.s3.analyticsaccelerator:*`

### AWS SDK v1 (`com.amazonaws:*`) — module-specific policy

The image does **not** provide AWS SDK v1 (its bundled Hadoop uses SDK v2), so it must be shipped by
whichever JAR actually performs `s3://` content retrieval:

| Module | SDK v1 in uber JAR | Why |
|---|---|---|
| `iis-wf-import` (`JAR_IMPORT`) | **bundled** | Runs `DocumentContentUrlBasedImporterJob` standalone, which downloads PDFs from the object store |
| `iis-wf-metadataextraction` (`JAR_METADATAEXTRACTION`) | **bundled** | `MetadataExtractionCacheChainJob` now imports the not-yet-cached content in-process |
| `iis-wf-report` (`JAR_REPORT`) | n/a | No AWS code on its classpath at all |

Omitting v1 causes, at runtime:
`java.lang.NoClassDefFoundError: com/amazonaws/auth/AWSCredentialsProvider`
(seen at `DocumentContentUrlBasedImporterJob.createRetrievalContext`, i.e. as soon as the first
partition builds its `ContentRetrievalContext`).

> History: v1 was briefly *excluded* from `JAR_METADATAEXTRACTION` (85 MB instead of 362 MB) on the
> strength of a source/bytecode/reachability audit showing metadata extraction never touched AWS.
> That audit was valid for the design at the time; it became invalid when content retrieval was
> folded into `MetadataExtractionCacheChainJob`, and the job promptly failed with the error above.
> The filter is gone. If the import is ever moved back out of that job, the exclusion can be
> restored — but it must be re-proven against the new call graph, not assumed.

AWS SDK v2 and the S3 analytics accelerator are still excluded from both uber JARs: they are only
needed by `hadoop-aws` (S3A paths), which the runtime image provides; the IIS code does not use them.

### Two different S3 mechanisms — do not conflate them

| | `s3://…` content URLs | `s3a://…` Hadoop paths |
|---|---|---|
| Where | `url` field of the `DocumentContent`/`DocumentMetadata` datastore, e.g. `s3://openaire-objectstore-prod/opendoar____::6f49…/arXiv_______::d266….pdf` | `-input` / `-output` / `-cacheRootDir` style path params |
| Read by | `ObjectStoreContentProviderUtils.getContentFromS3()` → `AmazonS3Client` | Hadoop `FileSystem` via `hadoop-aws` |
| API | **AWS SDK v1** (`com.amazonaws`) | **AWS SDK v2** (`software.amazon.awssdk`) |
| Supplied by | **the uber JAR** (bundled — see above) | the `spark:4.1.1` image (`-Phadoop-cloud` → `spark-hadoop-cloud_2.13-4.1.1.jar`) |
| Used by the ported code | **Yes** — this is how PDFs are fetched for extraction | No (`grep s3a://` → 0 hits in IIS Java and in the DAGs; the only `fs.s3a.*` occurrences are two credential *key names* read by `HadoopBasedS3CredentialsProvider`) |

So: content retrieval from the object store is entirely SDK v1 and is self-contained in the
`iis-wf-import` uber JAR. Excluding SDK v2 only affects S3A, which nothing uses yet. The full set of
`com.amazonaws` usages in the repo is 3 classes, all in `importer/content`
(`ContentRetrievalContext`, `HadoopBasedS3CredentialsProvider`, `ObjectStoreContentProviderUtils`),
and all of the referenced classes are verifiably present in the `iis-wf-import` jar.

Gotcha: `s3://` is **not** a Hadoop scheme. Putting an object-store URL into a path param
(`-input`, `-outputRoot`, `-cacheRootDir`, …) fails with *No FileSystem for scheme "s3"* — such paths
must be `hdfs://…` or, if ever needed, `s3a://…`.

Effect on artifact size:

| Module | Unfiltered | After filters |
|---|---|---|
| `iis-wf-import` | ~1.1 GB | ~327 MB (incl. AWS SDK v1) |
| `iis-wf-metadataextraction` | ~1.1 GB | ~362 MB (incl. AWS SDK v1 — needed for the in-process import) |
| `iis-wf-report` | ~29 MB | ~29 MB (no AWS deps) |
