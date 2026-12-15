# iis-workflows
Apache Airflow workflows utilized by the IIS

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
