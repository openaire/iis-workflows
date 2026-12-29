# iis-workflows
Apache Airflow workflows utilized by the IIS

## Ingest

`spark_ingest_html_plaintext` and `spark_ingest_webcrawl_fundings` convert
`DocumentText` Avro datastores as their Oozie counterparts did. Build the
`iis-wf-ingest` uber JAR with
`mvn package -pl iis-wf/iis-wf-ingest -am -Pshade-uber-jar -DskipTests` and supply its
deployed URL as `JAR_INGEST` when triggering either DAG. Both DAGs require
`input` and `output` paths; the output is replaced on each run, so the input
and output directories must not overlap. Malformed webcrawl XML is logged and
skipped, as are records without nonblank funding text.

## Crossref

`crossref_fuzzy_citations_export` exports Crossref citations matched by fuzzy
citation matching as OAF AtomicAction sequence files. It extracts citations
from merged reference metadata, unions them with the fuzzy citation matching
output, collapses and groups the citations, and finally triggers the
`spark_sequencefile_exporter` DAG with `input_citations` set and
`trust_level_threshold_document_referencedDocuments` left undefined so that all
citations are exported. Both external inputs (`inputMergedMetadataPath` and
`inputFuzzyCitationsPath`) and `workingDir` are DAG parameters; all intermediate
datastores, reports, and exported actions are written under `workingDir`.

## Collapsers

`spark_basic_collapser` and `spark_citation_collapser` replace the corresponding
Oozie workflows. Build the `iis-wf-transformers` uber JAR with
`mvn package -pl iis-wf/iis-wf-transformers -Pshade-uber-jar` and supply its
deployed URL as `JAR_TRANSFORMERS` when triggering either DAG. Both DAGs replace
their output directories; input, output and report paths must not overlap. The citation
report is written under `output_report_root_path/output_report_relative_path`
(default relative path: `citation`).

The basic collapser accepts a specific-record schema class, a string blocking
field (including nested paths), and `$ALL$` or comma-separated significant
fields. Custom `record_collapser` classes must implement the new
`eu.dnetlib.iis.wf.transformers.collapsers.RecordCollapser` interface; legacy
MapReduce collapser classes cannot be used unchanged. As in MapReduce, the
chosen record for ties and the order in which conflicting citation fields are
merged are not guaranteed across partitions.
