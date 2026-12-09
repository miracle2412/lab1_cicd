import os
import time
import logging

from kubernetes import client, config, watch
from kubernetes.client.exceptions import ApiException

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)

logger = logging.getLogger("databasebackup-controller")

GROUP = "backup.example.com"
VERSION = "v1alpha1"
PLURAL = "databasebackups"

NAMESPACE = os.getenv("NAMESPACE", "demo")
RECONCILE_INTERVAL = 15

BACKUP_SCRIPT = """
set -eu

timestamp=$(date -u +%Y%m%dT%H%M%SZ)
filename="/backups/${PGDATABASE}_${timestamp}_${HOSTNAME}.dump"
temporary="${filename}.tmp"

trap 'rm -f "$temporary"' EXIT

echo "Starting PostgreSQL backup"
echo "Database: $PGDATABASE"
echo "Host: $PGHOST"

pg_dump -Fc -f "$temporary"

mv "$temporary" "$filename"

echo "Backup completed successfully"
echo "Backup file: $filename"

ls -lh "$filename"
"""

config.load_incluster_config()

custom_api = client.CustomObjectsApi()
batch_api = client.BatchV1Api()
api_client = client.ApiClient()


def build_cronjob(resource):
    metadata = resource["metadata"]
    spec = resource["spec"]

    name = metadata["name"]
    namespace = metadata["namespace"]
    uid = metadata["uid"]

    return {
        "apiVersion": "batch/v1",
        "kind": "CronJob",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {
                "app": "postgres-backup",
                "managed-by": "databasebackup-controller"
            },
            "ownerReferences": [
                {
                    "apiVersion": f"{GROUP}/{VERSION}",
                    "kind": "DatabaseBackup",
                    "name": name,
                    "uid": uid,
                    "controller": True
                }
            ]
        },
        "spec": {
            "schedule": spec["schedule"],
            "timeZone": spec.get("timeZone", "Etc/UTC"),
            "concurrencyPolicy": "Forbid",
            "successfulJobsHistoryLimit": 3,
            "failedJobsHistoryLimit": 3,
            "jobTemplate": {
                "spec": {
                    "backoffLimit": 1,
                    "template": {
                        "metadata": {
                            "labels": {
                                "app": "postgres-backup"
                            }
                        },
                        "spec": {
                            "restartPolicy": "Never",
                            "automountServiceAccountToken": False,
                            "containers": [
                                {
                                    "name": "backup",
                                    "image": "postgres:16-alpine",
                                    "imagePullPolicy": "IfNotPresent",
                                    "command": [
                                        "/bin/sh",
                                        "-c",
                                        BACKUP_SCRIPT
                                    ],
                                    "envFrom": [
                                        {
                                            "secretRef": {
                                                "name": spec[
                                                    "connectionSecretName"
                                                ]
                                            }
                                        }
                                    ],
                                    "volumeMounts": [
                                        {
                                            "name": "backup-storage",
                                            "mountPath": "/backups"
                                        }
                                    ]
                                }
                            ],
                            "volumes": [
                                {
                                    "name": "backup-storage",
                                    "persistentVolumeClaim": {
                                        "claimName": spec["backupPVCName"]
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
    }


def matches_desired(actual, desired):
    """Compare managed fields, ignoring Kubernetes defaults."""

    if isinstance(desired, dict):
        return isinstance(actual, dict) and all(
            key in actual and matches_desired(actual[key], value)
            for key, value in desired.items()
        )

    if isinstance(desired, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(desired)
            and all(
                matches_desired(a, d)
                for a, d in zip(actual, desired)
            )
        )

    return actual == desired


def reconcile(resource):
    metadata = resource["metadata"]

    name = metadata["name"]
    namespace = metadata["namespace"]
    uid = metadata["uid"]

    if metadata.get("deletionTimestamp"):
        return

    desired = build_cronjob(resource)

    try:
        existing = batch_api.read_namespaced_cron_job(
            name=name,
            namespace=namespace
        )

    except ApiException as exc:
        if exc.status == 404:
            batch_api.create_namespaced_cron_job(
                namespace=namespace,
                body=desired
            )

            logger.info(
                "Created CronJob %s/%s",
                namespace,
                name
            )
            return

        raise

    owners = existing.metadata.owner_references or []

    owned = any(
        owner.uid == uid
        and owner.kind == "DatabaseBackup"
        and owner.api_version == f"{GROUP}/{VERSION}"
        and owner.controller is True
        for owner in owners
    )

    if not owned:
        logger.warning(
            "Ownership conflict: CronJob %s/%s belongs "
            "to another resource or has no controller owner",
            namespace,
            name
        )
        return

    actual = api_client.sanitize_for_serialization(existing)

    managed_metadata = {
        "labels": desired["metadata"]["labels"],
        "ownerReferences": desired["metadata"]["ownerReferences"]
    }

    spec_matches = matches_desired(
        actual.get("spec", {}),
        desired["spec"]
    )

    metadata_matches = matches_desired(
        actual.get("metadata", {}),
        managed_metadata
    )

    if spec_matches and metadata_matches:
        logger.debug("CronJob %s/%s is up to date", namespace, name)
        return

    patch = {
        "metadata": {
            **managed_metadata,
            "resourceVersion": existing.metadata.resource_version
        },
        "spec": desired["spec"]
    }

    batch_api.patch_namespaced_cron_job(
        name=name,
        namespace=namespace,
        body=patch
    )

    logger.info(
        "Updated CronJob %s/%s",
        namespace,
        name
    )


def safe_reconcile(resource):
    try:
        reconcile(resource)

    except ApiException as exc:
        logger.error(
            "Reconciliation failed: status=%s reason=%s",
            exc.status,
            exc.reason
        )

    except Exception:
        logger.exception("Unexpected reconciliation error")


def full_reconcile():
    resources = custom_api.list_namespaced_custom_object(
        group=GROUP,
        version=VERSION,
        namespace=NAMESPACE,
        plural=PLURAL
    )

    items = resources.get("items", [])

    logger.info(
        "Full reconciliation: %s DatabaseBackup resource(s)",
        len(items)
    )

    for resource in items:
        safe_reconcile(resource)

    return resources["metadata"]["resourceVersion"]


def run_controller():
    logger.info(
        "DatabaseBackup controller started in namespace %s",
        NAMESPACE
    )

    while True:
        watcher = watch.Watch()

        try:
            resource_version = full_reconcile()

            for event in watcher.stream(
                custom_api.list_namespaced_custom_object,
                group=GROUP,
                version=VERSION,
                namespace=NAMESPACE,
                plural=PLURAL,
                resource_version=resource_version,
                timeout_seconds=RECONCILE_INTERVAL,
                _request_timeout=(5, 30)
            ):
                event_type = event["type"]
                resource = event["object"]

                if event_type in ("ADDED", "MODIFIED"):
                    logger.info(
                        "Event %s: %s",
                        event_type,
                        resource["metadata"]["name"]
                    )

                    safe_reconcile(resource)

                elif event_type == "DELETED":
                    logger.info(
                        "DatabaseBackup deleted: %s",
                        resource["metadata"]["name"]
                    )

                elif event_type == "ERROR":
                    logger.warning(
                        "Watch error, restarting LIST/WATCH"
                    )
                    break

        except ApiException as exc:
            if exc.status == 410:
                logger.warning(
                    "ResourceVersion expired, performing new LIST"
                )
            else:
                logger.error(
                    "Kubernetes API error: %s",
                    exc
                )
                time.sleep(3)

        except Exception:
            logger.exception("Watch connection interrupted")
            time.sleep(3)

        finally:
            watcher.stop()


if __name__ == "__main__":
    run_controller()