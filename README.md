
# Task Manager — Item Manager

## Опис проєкту

Task Manager — розподілений вебзастосунок для управління
товарами з підтримкою CRUD-операцій: створення, перегляду,
редагування та видалення записів.

Проєкт розроблено в межах лабораторної роботи №4
з дисципліни «Методи та технології забезпечення CI/CD».

## Технології

- Backend: Python, FastAPI.
- Frontend: React, Vite, Nginx.
- База даних: PostgreSQL 16.
- ORM: SQLAlchemy.
- Міграції: Alembic.
- Контейнеризація: Docker, Docker Compose.
- Оркестрація: Kubernetes, Kind.
- Управління розгортанням: Helm.
- Маршрутизація: NGINX Ingress Controller.
- CI/CD: GitHub Actions.

## Архітектура застосунку

Frontend взаємодіє з Backend через REST API.
Backend здійснює читання та запис даних у PostgreSQL.
Окремий застосунок міграцій забезпечує створення
та оновлення структури бази даних.

## Локальний запуск

```bash
docker compose up -d --build
docker compose ps -a
```

Адреси компонентів:

- Frontend: http://localhost:3000
- Backend: http://localhost:8000
- Swagger UI: http://localhost:8000/docs

Зупинка компонентів:

```bash
docker compose stop
```

## Створення кластера Kubernetes

```bash
kind create cluster --name lab4 --image kindest/node:v1.34.0
kubectl --context kind-lab4 get nodes
```

## Підготовка Docker-образів

```bash
docker compose build
kind load docker-image lab1_cicd-backend:latest --name lab4
kind load docker-image lab1_cicd-frontend:latest --name lab4
kind load docker-image lab1_cicd-migration:latest --name lab4
docker exec lab4-control-plane crictl pull docker.io/library/postgres:16-alpine
```

## Перевірка Helm Chart

```bash
helm lint ./k8s
helm template task-manager ./k8s
```

## Розгортання застосунку

```bash
helm upgrade --install task-manager ./k8s --kube-context kind-lab4 --namespace task-manager --create-namespace --timeout 5m
```

Перевірка стану компонентів:

```bash
kubectl --context kind-lab4 get all -n task-manager
kubectl --context kind-lab4 get pvc -n task-manager
kubectl --context kind-lab4 logs job/db-migration -n task-manager -c migration
```

## Доступ до клієнтської частини

```bash
kubectl --context kind-lab4 port-forward service/frontend 3000:80 -n task-manager
```

Адреса: http://localhost:3000

## Налаштування Ingress

```bash
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm repo update
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx --kube-context kind-lab4 --namespace ingress-nginx --create-namespace --set controller.service.type=ClusterIP --timeout 10m
```

Додати до локального файлу hosts:

```text
127.0.0.1 webapp.lab.test
```

Виконати перенаправлення порту:

```bash
kubectl --context kind-lab4 port-forward svc/ingress-nginx-controller 8080:80 -n ingress-nginx
```

Адреса застосунку: http://webapp.lab.test:8080

Ingress Controller використовується виключно
в локальному навчальному середовищі.

## Пакування Helm Chart

```bash
helm lint ./k8s
helm package ./k8s --destination ./helm-package
```

Результат пакування:

helm-package/task-manager-0.1.0.tgz

Встановлення з архіву:

```bash
helm upgrade --install task-manager ./helm-package/task-manager-0.1.0.tgz --kube-context kind-lab4 --namespace task-manager --create-namespace
```

## CI/CD

GitHub Actions автоматизує:

1. Встановлення залежностей Python.
2. Запуск тестової бази даних PostgreSQL.
3. Застосування міграцій Alembic.
4. Виконання автоматизованих тестів pytest.
5. Збирання Docker-образу backend.
6. Збирання Docker-образу frontend.
7. Збирання Docker-образу migration.
8. Перевірку та пакування Helm Chart.
9. Збереження результатів збірки як артефактів.

У гілках розробки Docker-образи зберігаються
як артефакти GitHub Actions.

У гілці main передбачено публікацію Docker-образів
у Docker Hub з використанням секретів
DOCKERHUB_USERNAME та DOCKERHUB_TOKEN.

## Автор

Заіченко Юлія Павлівна

Група КС-42, спеціальність 122 «Комп'ютерні науки».

Харківський національний університет імені В. Н. Каразіна.

2026 рік.
