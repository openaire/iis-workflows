import os
import sys
import time
from datetime import timedelta

from airflow.sdk import Param, dag
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator

package_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(package_dir)

for path in (package_dir, parent_dir):
    if path not in sys.path:
        sys.path.append(path)

from spark_configurator import generate_spark_operator

EXECUTION_TIMEOUT = int(os.getenv("EXECUTION_TIMEOUT", 6))

default_args = {
    "execution_timeout": timedelta(days=EXECUTION_TIMEOUT),
    "retries": int(os.getenv("DEFAULT_TASK_RETRIES", 1)),
    "retry_delay": timedelta(seconds=int(os.getenv("DEFAULT_RETRY_DELAY_SECONDS", 60))),
}

_SEQUENCEFILE_EXPORTER_DAG_ID = "spark_sequencefile_exporter"
_SCHEMA_CITATION = "eu.dnetlib.iis.common.citations.schemas.Citation"


@dag(
    dag_id="crossref_fuzzy_citations_export",
    dag_display_name="Export Crossref citations matched by fuzzy citation matching as OAF entities",
    default_args=default_args,
    params={
        "JAR_TRANSFORMERS": Param(
            default="https://maven.ceon.pl/artifactory/iis-snapshots/eu/dnetlib/iis/iis-wf-transformers/1.3.0-SNAPSHOT/iis-wf-transformers-1.3.0-20261215.165608-21-uber.jar",
            type="string",
            description="iis-wf-transformers uber JAR containing the citation transformer jobs",
        ),
        "JAR_EXPORT": Param(
            default="https://maven.ceon.pl/artifactory/iis-snapshots/eu/dnetlib/iis/iis-wf-export-actionmanager/1.3.1-SNAPSHOT/iis-wf-export-actionmanager-1.3.1-20261210.141437-1-uber.jar",
            type="string",
            description="iis-wf-export-actionmanager uber JAR passed to the sequence-file exporter DAG",
        ),
        "SPARK_IMAGE": Param(
            default="docker-registry.openaire.eu/kubernetes_devel/spark:4.1.2",
            type="string",
            description="Spark Docker image",
        ),
        "HADOOP_USER_NAME": Param(
            default="marek.horst",
            type="string",
            description="Hadoop user name used when reading from and writing to HDFS",
        ),

        # --- I/O paths ---
        "inputMergedMetadataPath": Param(
            default="hdfs://nameservice1/user/dnet.production/iis/working_dirs/primary/transformers_metadatamerger/output_merged_metadata",
            type="string",
            description="Input Avro datastore with ExtractedDocumentMetadataMergedWithOriginal records "
                        "containing bibliographic references",
        ),
        "inputFuzzyCitationsPath": Param(
            default="hdfs://nameservice1/tmp/marek.horst/citationmatching/workingDir/matched_citations",
            type="string",
            description="Input Avro datastore with fuzzy citation matching output "
                        "(eu.dnetlib.iis.common.citations.schemas.Citation records). "
                        "One of the two citations union inputs",
        ),
        "workingDir": Param(
            default="hdfs://nameservice1/tmp/marek.horst/crossref_fuzzy_citations",
            type="string",
            description="HDFS working directory for intermediate datastores, reports, and exported actions",
        ),
        "action_set_id_document_referencedDocuments": Param(
            default=str(int(time.time() * 1000)),
            type="string",
            description="Action-set identifier for citation export, defaulting to the current time in milliseconds",
        ),

        # --- Spark tuning ---
        "sparkDriverMemory": Param(default="7g", type="string"),
        "sparkExecutorMemory": Param(default="10g", type="string"),
        "sparkExecutorMemoryOverhead": Param(default="2048", type="string"),
        "sparkExecutorInstances": Param(default=8, type="integer"),
        "sparkExecutorCores": Param(default=2, type="integer"),
        "sparkDynamicAllocation": Param(default=True, type="boolean"),
    },
    tags=["openaire", "iis", "crossref", "citations"],
    schedule=None,
)
def crossref_fuzzy_citations_export():
    hadoop_user_conf = {
        "spark.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
        "spark.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
        "spark.driverEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
        "spark.executorEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
        "spark.kubernetes.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
        "spark.kubernetes.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
    }

    spark_extra_conf = {
        "spark.driver.memory": "{{ params.get('sparkDriverMemory') }}",
        "spark.executor.memory": "{{ params.get('sparkExecutorMemory') }}",
        "spark.executor.memoryOverhead": "{{ params.get('sparkExecutorMemoryOverhead') }}",
        "spark.executor.instances": "{{ params.get('sparkExecutorInstances') }}",
        "spark.executor.cores": "{{ params.get('sparkExecutorCores') }}",
        "spark.dynamicAllocation.enabled": "{{ 'true' if params.get('sparkDynamicAllocation') else 'false' }}",
        **hadoop_user_conf,
    }
    dynamic_allocation = {
        "enabled": "{{ 'true' if params.get('sparkDynamicAllocation') else 'false' }}",
        "minExecutors": "1",
        "maxExecutors": "{{ params.get('sparkExecutorInstances') }}",
        "shuffleTrackingEnabled": "{{ 'true' if params.get('sparkDynamicAllocation') else 'false' }}",
    }

    transformers_citations_from_referencemetadata = generate_spark_operator(
        task_id="transformers_citations_from_referencemetadata",
        task_display_name="Extract Citation records from reference metadata",
        jar="{{ params.get('JAR_TRANSFORMERS') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.transformers.common.citations.from.referencemetadata.CitationsFromReferenceMetadataTransformerJob",
        arguments=[
            "-input", "{{ params.get('inputMergedMetadataPath') }}",
            "-output", "{{ params.get('workingDir') }}/transformers_citations_from_referencemetadata/output",
        ],
        dynamic_allocation=dynamic_allocation.copy(),
        spark_extra_conf=spark_extra_conf.copy(),
    )

    citations_union = generate_spark_operator(
        task_id="citations_union",
        task_display_name="Union fuzzy matched citations with citations extracted from reference metadata",
        jar="{{ params.get('JAR_TRANSFORMERS') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.transformers.common.union.UnionJob",
        arguments=[
            "-inputA", "{{ params.get('inputFuzzyCitationsPath') }}",
            "-inputB", "{{ params.get('workingDir') }}/transformers_citations_from_referencemetadata/output",
            "-output", "{{ params.get('workingDir') }}/citations_union/output",
            "-schemaClass", _SCHEMA_CITATION,
        ],
        dynamic_allocation=dynamic_allocation.copy(),
        spark_extra_conf=spark_extra_conf.copy(),
    )

    citations_collapser = generate_spark_operator(
        task_id="citations_collapser",
        task_display_name="Collapse citations and write report",
        jar="{{ params.get('JAR_TRANSFORMERS') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.transformers.collapsers.CitationCollapserJob",
        arguments=[
            "-input", "{{ params.get('workingDir') }}/citations_union/output",
            "-output", "{{ params.get('workingDir') }}/citations_collapser/output",
            "-outputReport", "{{ params.get('workingDir') }}/reports/citations_collapser",
        ],
        dynamic_allocation=dynamic_allocation.copy(),
        spark_extra_conf=spark_extra_conf.copy(),
    )

    transformers_export_citations = generate_spark_operator(
        task_id="transformers_export_citations",
        task_display_name="Group Citation records by source document",
        jar="{{ params.get('JAR_TRANSFORMERS') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.transformers.export.citations.ExportCitationsTransformerJob",
        arguments=[
            "-input", "{{ params.get('workingDir') }}/citations_collapser/output",
            "-output", "{{ params.get('workingDir') }}/transformers_export_citations/output",
        ],
        dynamic_allocation=dynamic_allocation.copy(),
        spark_extra_conf=spark_extra_conf.copy(),
    )

    export_actionmanager_sequencefile = TriggerDagRunOperator(
        task_id="export_actionmanager_sequencefile",
        task_display_name="Export grouped citations as OAF AtomicAction sequence files",
        trigger_dag_id=_SEQUENCEFILE_EXPORTER_DAG_ID,
        conf={
            "JAR": "{{ params.get('JAR_EXPORT') }}",
            "SPARK_IMAGE": "{{ params.get('SPARK_IMAGE') }}",
            "HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "input_citations": "{{ params.get('workingDir') }}/transformers_export_citations/output",
            "output": "{{ params.get('workingDir') }}/atomic_actions",
            "action_set_id_document_referencedDocuments": "{{ params.get('action_set_id_document_referencedDocuments') }}",
            "sparkDriverMemory": "{{ params.get('sparkDriverMemory') }}",
            "sparkExecutorMemory": "{{ params.get('sparkExecutorMemory') }}",
        },
        wait_for_completion=True,
        deferrable=False,
        poke_interval=60,
        allowed_states=["success"],
        failed_states=["failed"],
    )

    (
        transformers_citations_from_referencemetadata
        >> citations_union
        >> citations_collapser
        >> transformers_export_citations
        >> export_actionmanager_sequencefile
    )


crossref_fuzzy_citations_export()
