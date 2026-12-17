"""Airflow port of the basic collapser Oozie workflow."""

import os
import sys
from datetime import timedelta

from airflow.sdk import dag, Param

repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if repo_root not in sys.path:
    sys.path.append(repo_root)

from spark_configurator import generate_spark_operator

default_args = {
    "execution_timeout": timedelta(days=int(os.getenv("EXECUTION_TIMEOUT", 6))),
    "retries": int(os.getenv("DEFAULT_TASK_RETRIES", 1)),
    "retry_delay": timedelta(seconds=int(os.getenv("DEFAULT_RETRY_DELAY_SECONDS", 60))),
}


@dag(
    dag_id="spark_basic_collapser",
    dag_display_name="Collapse Avro records by a blocking field",
    default_args=default_args,
    params={
        "JAR_TRANSFORMERS": Param(
            default="https://maven.ceon.pl/artifactory/iis-snapshots/eu/dnetlib/iis/iis-wf-transformers/1.3.0-SNAPSHOT/iis-wf-transformers-1.3.0-20261215.165608-21-uber.jar", 
            type="string", minLength=1, description="Newly built iis-wf-transformers uber JAR"),
        "SPARK_IMAGE": Param(
            default="docker-registry.openaire.eu/kubernetes_devel/spark:4.1.2", 
            type="string"),
        "HADOOP_USER_NAME": Param(
            default="marek.horst", 
            type="string", minLength=1),
        "input": Param(
            default="/user/dnet.production/iis/working_dirs/primary/primary_import/extracted_document_metadata", 
            type="string", minLength=1, description="Input Citation Avro datastore"),
        "output": Param(
            default="/tmp/marek.horst/basic_collapser/output", 
            type="string", minLength=1, description="Output Citation Avro datastore; replaced on each run"),
        "schema": Param(
            default="eu.dnetlib.iis.metadataextraction.schemas.ExtractedDocumentMetadata", 
            type="string", minLength=1, description="Fully qualified Avro specific-record class"),
        "blocking_field": Param(
            default="id", 
            type="string", minLength=1, description="String field path, e.g. id or data.id"),
        "significant_fields": Param(
            default="references,publicationTypeName,abstract,externalIdentifiers,title,journal,pages,year", 
            type="string", description="Comma-separated fields, or $ALL$"),
        "record_collapser": Param(
            default="eu.dnetlib.iis.wf.transformers.collapsers.BestFilledCollapser",
            type="string",
            description="Spark RecordCollapser implementation on the JAR classpath",
        ),
        "sparkDriverMemory": Param(default="7g", type="string"),
        "sparkExecutorMemory": Param(default="7g", type="string"),
        "sparkExecutorOverhead": Param(default="1024", type="string"),
        "sparkExecutorCores": Param(default=2, type="integer", description="CPU cores per Spark executor"),
    },
    tags=["openaire", "iis", "transformers", "collapsers"],
    schedule=None,
)
def spark_basic_collapser():
    generate_spark_operator(
        task_id="collapser",
        task_display_name="Collapse records by blocking field",
        jar="{{ params.get('JAR_TRANSFORMERS') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.transformers.collapsers.BasicCollapserJob",
        arguments=[
            "-input", "{{ params.get('input') }}",
            "-output", "{{ params.get('output') }}",
            "-schemaClass", "{{ params.get('schema') }}",
            "-blockingField", "{{ params.get('blocking_field') }}",
            "-significantFields", "{{ params.get('significant_fields') }}",
            "-recordCollapser", "{{ params.get('record_collapser') }}",
        ],
        spark_extra_conf={
            "spark.driver.memory": "{{ params.get('sparkDriverMemory') }}",
            "spark.executor.cores": "{{ params.get('sparkExecutorCores') }}",
            "spark.executor.memory": "{{ params.get('sparkExecutorMemory') }}",
            "spark.executor.memoryOverhead": "{{ params.get('sparkExecutorOverhead') }}",
            "spark.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.driverEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.executorEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.kubernetes.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.kubernetes.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
        },
    )


spark_basic_collapser()
