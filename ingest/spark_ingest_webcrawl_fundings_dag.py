"""Extract funding text from webcrawl XML DocumentText records."""

import os
import sys
from datetime import timedelta

from airflow.sdk import Param, dag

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
    dag_id="spark_ingest_webcrawl_fundings",
    dag_display_name="Ingest webcrawl funding text",
    default_args=default_args,
    params={
        "JAR_INGEST": Param(default="https://maven.ceon.pl/artifactory/iis-snapshots/eu/dnetlib/iis/iis-wf-ingest/1.3.0-SNAPSHOT/iis-wf-ingest-1.3.0-20261229.171155-1-uber.jar", type="string", minLength=1, description="Deployed iis-wf-ingest uber JAR URL"),
        "input": Param(default="/user/dnet.production/iis/working_dirs/primary/primary_import/wos", type="string", minLength=1, description="Input webcrawl XML DocumentText Avro datastore"),
        "output": Param(default="/tmp/marek.horst/ingest_webcrawl_funding/output", type="string", minLength=1, description="Output DocumentText Avro datastore; replaced on each run"),
        "SPARK_IMAGE": Param(default="docker-registry.openaire.eu/kubernetes_devel/spark:4.1.2", type="string"),
        "HADOOP_USER_NAME": Param(default="marek.horst", type="string", minLength=1),
        "sparkDriverMemory": Param(default="2g", type="string"),
        "sparkExecutorMemory": Param(default="2g", type="string"),
        "sparkExecutorOverhead": Param(default="512", type="string"),
        "sparkExecutorCores": Param(default=2, type="integer", minimum=1),
    },
    tags=["openaire", "iis", "ingest"],
    schedule=None,
)
def spark_ingest_webcrawl_fundings():
    generate_spark_operator(
        task_id="ingest",
        task_display_name="Extract funding text from webcrawl XML",
        jar="{{ params.get('JAR_INGEST') }}",
        image="{{ params.get('SPARK_IMAGE') }}",
        main_class="eu.dnetlib.iis.wf.ingest.webcrawl.fundings.WebcrawlFundingsIngesterJob",
        arguments=["-input", "{{ params.get('input') }}", "-output", "{{ params.get('output') }}"],
        spark_extra_conf={
            "spark.driver.memory": "{{ params.get('sparkDriverMemory') }}",
            "spark.executor.memory": "{{ params.get('sparkExecutorMemory') }}",
            "spark.executor.memoryOverhead": "{{ params.get('sparkExecutorOverhead') }}",
            "spark.executor.cores": "{{ params.get('sparkExecutorCores') }}",
            "spark.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.driverEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.executorEnv.SPARK_USER": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.kubernetes.driverEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
            "spark.kubernetes.executorEnv.HADOOP_USER_NAME": "{{ params.get('HADOOP_USER_NAME') }}",
        },
    )


spark_ingest_webcrawl_fundings()
