# Primary workflow migration inventory

This is an inventory of **workflow orchestration still to migrate**, not an implementation plan
for rewriting Spark jobs. No Airflow workflows are created by this document. The intended location
for the new primary DAG definitions is [`primary/`](primary/).

## Scope and status

Starting at [`primary/main/oozie_app/workflow.xml`](../iis/iis-wf/iis-wf-primary/src/main/resources/eu/dnetlib/iis/wf/primary/main/oozie_app/workflow.xml),
the tree below follows each actual `<sub-workflow>` action and resolves its alias through the
adjacent `import.txt`. It includes disabled-by-default branches and both known dynamic cache
extractor choices. It also notes ordinary actions that a new parent must implement. The tree is
an **invocation hierarchy**, not a depiction of execution order; the ordering and fork/join
requirements are described separately below.

The traversal found **77 distinct workflow files through literal sub-workflow paths**, plus **six**
additional files through the two dynamic extractor alternatives: 83 existing source workflows in
total. Three additional imported workflow paths are referenced but missing from this checkout.
Repeated invocations are shown where useful. An import alone is not proof of an invocation:
`primary/main` imports `transformers_idextractor` without invoking it there, and the citation
collapser imports the basic collapser without invoking it. The identifier extractor *is* invoked
under `primary/import`. Cache-chain extractor imports are different: they are selected dynamically,
as explained below. Script/resource `import.txt` files below `lib/scripts` are not workflow imports.

Status markers:

- **TODO** — production Airflow orchestration for this invocation is missing. This does **not**
  mean the underlying Spark/Java implementation necessarily needs porting.
- **REUSE** — an Airflow DAG exists; it still has to be connected and its inputs, outputs and
  behavior validated in the primary workflow. A thin DAG may instead be inlined.
- **COVERED** — incorporated inside an existing DAG or Spark job; no separate DAG is required for
  this occurrence. The containing workflow still needs integration and verification.
- **PARTIAL** — an implementation or reusable pattern exists, but this invocation is not
  completely covered.
- **BLOCKED** — a referenced source or needed implementation could not be found; resolve before
  claiming the corresponding optional functionality is migrated.

Names in the tree are classpath paths relative to `eu/dnetlib/iis/wf/`, with `/oozie_app`
omitted. For example, `primary/import` refers to `.../primary/import/oozie_app/workflow.xml`.
Source directory links are provided in [Source index](#source-index). `tests/`, `samples/` and
`crossref/` DAGs are excluded as production equivalents. A test DAG can demonstrate a Spark job,
but is not a production workflow.

## Workflow tree and remaining work

```text
TODO     primary/main
├─ TODO     primary/validate_output
├─ TODO     primary/import
│  ├─ TODO     importer/concept
│  ├─ TODO     importer/infospace
│  ├─ TODO     transformers/importer/documentmetadata/idextractor
│  ├─ REUSE    importer/content_url/chain
│  │  ├─ COVERED  importer/content_url/core_parquet
│  │  ├─ COVERED  transformers/idreplacer
│  │  ├─ COVERED  transformers/common/existencefilter
│  │  └─ COVERED  importer/content_url/dedup
│  ├─ TODO     importer/plaintext                         [two calls: WoS and HTML]
│  ├─ REUSE    ingest/html/plaintext
│  ├─ REUSE    metadataextraction/cache/identify_by_checksum [PMC]
│  │  ├─ COVERED  transformers/metadataextraction/checksum/preprocessing
│  │  ├─ PARTIAL  metadataextraction/cache/chain           [lookup/cold-start differences below]
│  │  │  ├─ COVERED  transformers/metadataextraction/skip_extracted
│  │  │  ├─ PARTIAL  metadataextraction/cache/update      [builder exists; lookup disables updates]
│  │  │  │  ├─ COVERED  metadataextraction/prefetched     [dynamic PDF selector]
│  │  │  │  │  ├─ COVERED  importer/content
│  │  │  │  │  └─ COVERED  metadataextraction/core
│  │  │  │  ├─ COVERED  ingest/pmc/prefetched             [dynamic PMC selector]
│  │  │  │  │  ├─ COVERED  importer/plaintext             [PMC occurrence only]
│  │  │  │  │  ├─ COVERED  ingest/pmc/metadata
│  │  │  │  │  └─ COVERED  transformers/ingest/pmc/metadata
│  │  │  │  └─ COVERED  transformers/common/union         [cache merge occurrences]
│  │  │  ├─ COVERED  transformers/common/union            [cache output occurrence]
│  │  │  └─ PARTIAL  metadataextraction/cache/create     [builder exists; cold-start difference]
│  │  ├─ COVERED  transformers/metadataextraction/checksum/postprocessing/meta
│  │  └─ COVERED  transformers/metadataextraction/checksum/postprocessing/fault
│  ├─ REUSE    metadataextraction/cache/identify_by_checksum [PDF; second invocation]
│  ├─ TODO     transformers/common/union                  [PDF + PMC metadata]
│  ├─ BLOCKED  importer/patent                            [optional]
│  └─ PARTIAL  report/pushgateway/process                 [import metrics]
├─ TODO     primary/processing
│  ├─ TODO     transformers/metadataextraction/documenttext
│  ├─ TODO     transformers/common/union                  [document text]
│  ├─ REUSE    collapsers/basic_collapser
│  ├─ TODO     transformers/metadatamerger
│  ├─ [project branch, optional]
│  │  ├─ REUSE    ingest/webcrawl/fundings
│  │  ├─ TODO     transformers/common/union               [project text]
│  │  ├─ TODO     referenceextraction/project/input_filter
│  │  └─ TODO     referenceextraction/project/main
│  │     ├─ TODO     referenceextraction/project/input_filter [second invocation]
│  │     ├─ REUSE    referenceextraction/project/sqlite_builder [main + TARA]
│  │     ├─ TODO     referenceextraction/project/main_sqlite
│  │     ├─ TODO     referenceextraction/project/tara_main
│  │     ├─ TODO     transformers/common/uniondedup
│  │     └─ TODO     referenceextraction/project/funder_report
│  ├─ [dataset branch, optional]
│  │  └─ TODO     referenceextraction/dataset/main
│  │     ├─ TODO     referenceextraction/dataset/input_filter
│  │     ├─ TODO     referenceextraction/dataset/opentrials/main
│  │     │  ├─ REUSE    referenceextraction/dataset/opentrials/sqlite_builder
│  │     │  └─ TODO     referenceextraction/dataset/opentrials/main_sqlite
│  │     ├─ TODO     referenceextraction/dataset/datacite/main
│  │     │  ├─ REUSE    referenceextraction/dataset/datacite/sqlite_builder
│  │     │  └─ TODO     referenceextraction/dataset/datacite/main_sqlite
│  │     ├─ TODO     transformers/common/union
│  │     └─ TODO     referenceextraction/dataset/output_transformer
│  ├─ [PDB branch, optional]
│  │  ├─ TODO     referenceextraction/pdb/main
│  │  └─ TODO     transformers/export/concepts           [PDB occurrence]
│  ├─ [software URL branch, optional]
│  │  └─ TODO     referenceextraction/softwareurl/main
│  │     └─ TODO     referenceextraction/softwareurl/sh_matching
│  ├─ [patent branch, optional]
│  │  └─ TODO     referenceextraction/patent/main
│  │     └─ TODO     referenceextraction/patent/main_sqlite
│  ├─ [research initiative branch, optional]
│  │  ├─ TODO     referenceextraction/researchinitiative/main
│  │  │  ├─ REUSE    referenceextraction/researchinitiative/sqlite_builder
│  │  │  └─ TODO     referenceextraction/researchinitiative/main_sqlite
│  │  └─ TODO     transformers/export/concepts           [research initiative occurrence]
│  ├─ [community branch, optional]
│  │  ├─ TODO     referenceextraction/community/main
│  │  │  ├─ REUSE    referenceextraction/community/sqlite_builder
│  │  │  ├─ TODO     referenceextraction/community/main_sqlite
│  │  │  └─ TODO     referenceextraction/concept/root_conceptid_report
│  │  └─ TODO     transformers/export/concepts           [community occurrence]
│  ├─ [COVID-19 branch, optional]
│  │  ├─ REUSE    referenceextraction/covid19/main
│  │  └─ TODO     transformers/export/concepts           [COVID-19 occurrence]
│  ├─ [EOSC service branch, optional]
│  │  └─ TODO     referenceextraction/service/main
│  │     ├─ REUSE    referenceextraction/service/sqlite_builder
│  │     └─ TODO     referenceextraction/service/main_sqlite
│  ├─ BLOCKED  documentsclassification                    [optional; source absent]
│  ├─ [citation matching branch, optional]
│  │  ├─ REUSE    citationmatching/direct
│  │  ├─ REUSE    citationmatching/fuzzy
│  │  ├─ TODO     transformers/common/citations/from/referencemetadata
│  │  ├─ TODO     transformers/common/union3
│  │  ├─ REUSE    collapsers/citation
│  │  └─ TODO     transformers/export/citations
│  ├─ BLOCKED  documentssimilarity/input_transformer       [optional; source absent]
│  ├─ BLOCKED  documentssimilarity/chain                   [optional; source absent]
│  ├─ [affiliation branch]
│  │  ├─ REUSE    affmatching/main
│  │  ├─ TODO     affmatching/projectbased
│  │  └─ TODO     affmatching/dedup
│  └─ PARTIAL  report/pushgateway/process                 [processing metrics]
├─ PARTIAL  primary/export
│  ├─ REUSE    export/actionmanager/sequencefile
│  ├─ COVERED  export/actionmanager/entity/software
│  ├─ BLOCKED  export/actionmanager/entity/patent          [optional entity export]
│  ├─ COVERED  export/actionmanager/relation/citation
│  └─ COVERED  report/pushgateway/process                [export occurrence]
└─ PARTIAL  report/builder                                [main final report]
```

### Cache selector and external cache builder

The legacy [`cache/chain` imports](../iis/iis-wf/iis-wf-metadataextraction/src/main/resources/eu/dnetlib/iis/wf/metadataextraction/cache/chain/oozie_app/import.txt)
contain `metadata_extractor` and `ingest_pmc_metadata`. They are not literal sub-workflow paths:
`cache/create` and `cache/update` receive `${metadata_extractor_app_path}`, constructed from
`${metadata_extractor_app_name}`. The default PDF selector and the PMC override in primary import
lead to the two branches shown above. The chain defaults to
`active_metadata_extraction=false`; configuration propagation can affect legacy behavior. The
existing checksum DAG **always** passes `-activeMetadataExtraction=false`, so it is a cache
lookup, not a replacement for a run that extracts missing records. There is also a cold-cache
difference: with nonempty input and no existing cache ID, the legacy chain enters `cache/create`
before checking that flag, whereas the current lookup job disables extraction and cache writes.
Do not assume equivalent cold-start behavior.

The separate [`spark_metadataextraction_cache_builder`](metadataextraction/spark_metadataextraction_cache_builder_dag.py)
already performs cache creation/update with PDF and PMC modes, including the respective prefetched
operations inside `MetadataExtractionCacheChainJob`. It is **not called by primary/main** and is
therefore an external cache-population workflow, not an omitted direct child to add blindly.
Arrange for the appropriate PDF and PMC caches to be populated independently, with distinct cache
locations, and decide explicitly how to support any legacy run that enabled extraction in the
checksum chain. See the [cache-chain implementation](../iis/iis-wf/iis-wf-metadataextraction/src/main/java/eu/dnetlib/iis/wf/metadataextraction/cache/MetadataExtractionCacheChainJob.java)
and [metadata extraction notes](metadataextraction/README.md).

### Missing sources and a partial export

1. **Patent import and patent entity export:** the legacy
   [patent importer](../iis/iis-wf/iis-wf-import/src/main/resources/eu/dnetlib/iis/wf/importer/patent/oozie_app/workflow.xml)
   names `PatentReaderJob`, and the [patent exporter](../iis/iis-wf/iis-wf-export-actionmanager/src/main/resources/eu/dnetlib/iis/wf/export/actionmanager/entity/patent/oozie_app/workflow.xml)
   names `PatentExporterJob`; neither class was found in the checked-in source. Check whether
   they are supplied by another artifact or need restoration/replacement before enabling patent
   processing. This is a source-availability finding, not proof about deployed JAR contents.
2. The existing [primary export DAG](primary/export_dag.py) has software and citation-relation
   branches but **no patent entity exporter** or `active_export_patent` branch. Its
   [sequence-file exporter](sequencefile-exporter-on-k8s/spark_sequencefile_exporter_dag.py)
   exports document-to-patent *relations*; that does not supply the legacy patent *entities*.
   The Oozie patent exporter accepts both patent metadata and document-to-patent input and writes
   both entities and relations. Restore/replace the missing behavior and reconcile relation
   destinations so two exporters do not overwrite or duplicate one another. Do not mark the
   entire patent branch as done merely because relation export exists.
3. [`primary/processing/import.txt`](../iis/iis-wf/iis-wf-primary/src/main/resources/eu/dnetlib/iis/wf/primary/processing/oozie_app/import.txt)
   references `documentsclassification`, `documentssimilarity/input_transformer`, and
   `documentssimilarity/chain`, but no matching workflow sources were found in this checkout.
   Their flags default to false in primary. Identify their source/artifacts and desired support;
   preserve the disabled-path outputs in the meantime, rather than silently treating enabled
   branches as implemented.

The [remove-references DAG](metadataextraction/spark_remove_references_dag.py) exists, but no
corresponding sub-workflow invocation was found in this primary tree; do not count it as a
replacement for a missing primary node without a separate requirement. The generic SQLite builder
also supports a patent builder, but `referenceextraction/patent/main` does not invoke that builder:
its database is an external input in this tree.

## Existing Airflow definitions and recommended boundaries

These are source-code findings, not claims that the DAGs have been deployed or validated together.
When using a DAG, deploy its dependencies, pass run-specific paths and parameters, wait for
completion, and propagate failure; do not rely on development defaults.

| Existing definition | Legacy coverage | Suggested treatment |
|---|---|---|
| [primary/export_dag.py](primary/export_dag.py) | `primary/export`, except patent entity branch | Keep as a substantial child; complete the partial branch and integrate it. |
| [sequencefile exporter](sequencefile-exporter-on-k8s/spark_sequencefile_exporter_dag.py) | `export/actionmanager/sequencefile` | Keep as a substantial child already triggered by export; pass all action-set IDs, inputs, thresholds and output paths. |
| [content URL chain](import/spark_content_url_chain_dag.py) | `importer/content_url/chain` and its children | Keep as a reusable multi-step child; called by primary import and the separate cache builder. |
| [checksum cache lookup](metadataextraction/spark_metadataextraction_cache_identify_by_checksum_dag.py) | `metadataextraction/cache/identify_by_checksum` | Keep as a reusable child; invoke once per PDF/PMC mode with the correct cache and paths. |
| [metadata cache builder](metadataextraction/spark_metadataextraction_cache_builder_dag.py) | External `metadataextraction/cache/builder`; PDF/PMC dynamic extractor and cache internals | Keep independent; it is not a direct primary child. |
| [fuzzy citation matching](citationmatching-on-k8s/spark_citationmatching_dag.py) | `citationmatching/fuzzy` | Keep as a multi-step child or group its three tasks within a bounded citation section. |
| [direct citation matching](citationmatching-direct-on-k8s/spark_citation_matching_dag.py) | `citationmatching/direct` | Thin; trigger or inline its Spark task in the citation section. |
| [affiliation matching](affmatching-on-k8s/spark_affmatching_dag.py) | `affmatching/main` only | Thin; trigger or inline, then add project-based matching and dedup. |
| [basic collapser](collapsers/spark_basic_collapser_dag.py), [citation collapser](collapsers/spark_citation_collapser_dag.py) | Both collapser workflows | Thin; inline their Spark tasks when that keeps parent flow clear. |
| [HTML/plaintext ingest](ingest/spark_ingest_html_plaintext_dag.py), [webcrawl funding ingest](ingest/spark_ingest_webcrawl_fundings_dag.py) | Their respective ingest workflows | Thin; inline or trigger. Text URL retrieval is a separate missing primary-import invocation. |
| [COVID-19 extraction](referenceextraction/spark_referenceextraction_covid19_dag.py) | `referenceextraction/covid19/main` | Reuse as a child or inline its Spark task; still add concept export. Script staging is disabled in this DAG, so supply a populated `scriptDirPath` or implement staging. |
| [generic SQLite builder](referenceextraction/spark_referenceextraction_generic_builder_dag.py) | Project, dataset OpenTrials/DataCite, research initiative, community and service `sqlite_builder` occurrences | Reuse one parameterized implementation; trigger or inline its pod operation within bounded extraction sections. |

`report/pushgateway/process` is already implemented inline for export; reuse that pattern for
import and processing, rather than automatically adding another child DAG. `report/builder` is
implemented inline in the cache builder with `ReportMerger` and an optional report copy; adapt
those tasks to the primary report inputs and destination. The optional copies in existing export
and cache-builder DAGs trigger [`spark_distcp`](../airflow-workflows/graph-pipeline/spark_distcp.py)
from another repository. Ensure that DAG is deployed and accessible when those paths are enabled,
or provide an equivalent copy operation.

## Execution and integration checklist

- **Primary main:** preserve the legacy sequence: initialize working directory, validate the
  destination, copy version information, import, process, export, collect execution-time
  information and build the final report. `primary/validate_output` touches then removes a
  destination marker; implement equivalent validation directly if appropriate. Preserve
  externally visible failure behavior and decide how to represent Oozie timing reports in
  Airflow rather than invoking an Oozie service.
- **Import:** preserve the parallel concept / InformationSpace / conditional patent branches.
  InformationSpace leads to identifier extraction, optional ID mapping/filtering controlled by
  `match_content_with_metadata`, then content URL import. Fan out to WoS, HTML plus plaintext
  ingest, PMC cache lookup and PDF cache lookup; join before the metadata union. Preserve the
  final import join, fault copies, conditional side-product cleanup and metric push. The parent
  maps `active_referenceextraction_patent` to `active_import_patent`.
- **Processing:** create document text, union it, collapse extracted metadata and merge with
  source metadata. Then preserve the fork of project, dataset, PDB, software URL, patent,
  COVID-19 and service branches and their join. Research initiative and community follow the
  join, then classification, citation, similarity and affiliation, in that order. Within
  datasets, OpenTrials and DataCite run in parallel before union/dedup. Keep project extraction
  output available to the later affiliation steps.
- **Feature flags and empty outputs:** primary defaults all reference-extraction flags, citation
  matching, classification and similarity to false, while `active_document_affiliation` defaults
  to true. Preserve each conditional's skip path, including schema-correct empty outputs expected
  downstream; merely skipping an Airflow task is not necessarily equivalent. Preserve report
  paths/counters, optional copy behavior, output schemas, action-set IDs, failure propagation,
  retry safety, cache locking and cleanup semantics.
- **Citation and affiliation:** direct matching precedes fuzzy matching, followed by citation
  extraction, three-way union, collapser and export transformer. Affiliation matching is only the
  first of three steps: project-based matching and provenance-aware dedup still need production
  orchestration. Existing test DAGs for the transformer jobs are not production replacements.
- **Export:** wire all primary outputs to the existing export DAG, including flags and thresholds.
  Validate the software branch's additional metadata-input condition in the Airflow port against
  the legacy condition. Close the patent gap above and check optional input handling, report
  push, remote copy and action-set output layout.
- **Validate end-to-end:** compare enabled and disabled paths, empty inputs, separate PMC/PDF
  cache states, expected Avro schemas and report entries, output destinations, failures and retries
  against the Oozie behavior. Validate optional branches separately from the default run; the
  presence of a DAG or Spark class alone is not evidence of behavioral parity.

## Source index

Each link points to the listed tree prefix under `eu/dnetlib/iis/wf/`. To locate a workflow,
append only the part of its tree path **after** that prefix, followed by `/oozie_app/workflow.xml`.

| Tree prefix | Source directory |
|---|---|
| `primary` | [primary](../iis/iis-wf/iis-wf-primary/src/main/resources/eu/dnetlib/iis/wf/primary/) |
| `importer` | [importer](../iis/iis-wf/iis-wf-import/src/main/resources/eu/dnetlib/iis/wf/importer/) |
| `ingest/html`, `ingest/webcrawl` | [ingest](../iis/iis-wf/iis-wf-ingest/src/main/resources/eu/dnetlib/iis/wf/ingest/) |
| `ingest/pmc` | [ingest/pmc](../iis/iis-wf/iis-wf-ingest-pmc/src/main/resources/eu/dnetlib/iis/wf/ingest/pmc/) |
| `metadataextraction` | [metadataextraction](../iis/iis-wf/iis-wf-metadataextraction/src/main/resources/eu/dnetlib/iis/wf/metadataextraction/) |
| `transformers` | [transformers](../iis/iis-wf/iis-wf-transformers/src/main/resources/eu/dnetlib/iis/wf/transformers/) |
| `referenceextraction` | [referenceextraction](../iis/iis-wf/iis-wf-referenceextraction/src/main/resources/eu/dnetlib/iis/wf/referenceextraction/) |
| `collapsers` | [collapsers](../iis/iis-wf/iis-wf-collapsers/src/main/resources/eu/dnetlib/iis/wf/collapsers/) |
| `citationmatching/direct` | [citationmatching/direct](../iis/iis-wf/iis-wf-citationmatching-direct/src/main/resources/eu/dnetlib/iis/wf/citationmatching/direct/) |
| `citationmatching/fuzzy` | [citationmatching/fuzzy](../iis/iis-wf/iis-wf-citationmatching/src/main/resources/eu/dnetlib/iis/wf/citationmatching/fuzzy/) |
| `affmatching` | [affmatching](../iis/iis-wf/iis-wf-affmatching/src/main/resources/eu/dnetlib/iis/wf/affmatching/) |
| `export/actionmanager` | [export/actionmanager](../iis/iis-wf/iis-wf-export-actionmanager/src/main/resources/eu/dnetlib/iis/wf/export/actionmanager/) |
| `report` | [report](../iis/iis-wf/iis-wf-report/src/main/resources/eu/dnetlib/iis/wf/report/) |
