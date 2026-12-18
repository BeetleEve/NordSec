# NordSec • ветка justify • локальный запуск

## Установка в Windows 11 x64

1. В PowerShell от администратора выполните `wsl --install`, если WSL ещё отсутствует. Перезагрузите компьютер и завершите начальную настройку. Выполните `wsl --update`.
2. Установите [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) с WSL 2 и запустите его в режиме Linux containers. Встроенный Kubernetes можно оставить выключенным.
3. В обычном PowerShell установите Python командой `winget install -e --id Python.Python.3.12`, если Python ещё не установлен. Откройте новое окно. Проверьте `python --version`, `docker info` и `docker compose version`. При необходимости замените python на py -3. В Linux и macOS используйте python3 и установите Docker с Compose v2.
4. Работайте из каталога с deploy.py. Остановите предыдущий стенд, если он занимает порт 8000. Запуск main.py и установка PostgreSQL на компьютере не нужны.

## Docker Compose

```powershell
python deploy.py up
python deploy.py ps
python deploy.py moderator
python deploy.py check
```

Откройте http://127.0.0.1:8000/ . Команда moderator один раз создаёт пользователя moderator со скрытым вводом пароля. Участники регистрируются через сайт. Для Django admin при необходимости выполните `python deploy.py admin`. Проверка ps показывает завершённый migrate с кодом 0 и работающие web, postgres, worker. Журнал доступен через `python deploy.py logs`. Остановите сервисы командой `python deploy.py down`, повторите up для запуска с теми же данными. Сохраните .runtime/justify/compose.env в защищённом месте. Не передавайте его с исходниками.

## Kubernetes в kind

```powershell
winget install -e --id Kubernetes.kind
winget install -e --id Kubernetes.kubectl
```

Откройте новый PowerShell в папке проекта. Если kubectl уже доступен, пропустите его установку.

```powershell
kind version
kubectl version --client
python deploy.py k8s
python deploy.py status
python deploy.py kmoderator
python deploy.py open
```

Оставьте окно открытым. Во втором окне из корня проекта выполните `python deploy.py kcheck` и откройте http://127.0.0.1:8081/ . При необходимости создайте администратора через kadmin. Ctrl+C завершает только перенаправление порта. Кластер kind nordsec-justify продолжает работать. Повторный запуск k8s обновляет приложение. Для диагностики в PowerShell используйте

```powershell
kubectl --kubeconfig .runtime/justify/kind.yaml -n nordsec get events --sort-by=.metadata.creationTimestamp
kubectl --kubeconfig .runtime/justify/kind.yaml -n nordsec logs deployment/web -c migrate
kubectl --kubeconfig .runtime/justify/kind.yaml -n nordsec logs deployment/web -c web
```

Если PVC остаётся Pending, проверьте наличие стандартного StorageClass в kind. При удалении кластера его локальные тома могут быть утрачены. Не удаляйте кластер для штатного завершения показа.

## Границы стенда

Каждый вариант создаёт отдельную пустую базу с миграциями и справочниками. Данные из newdesign и локального PostgreSQL не импортируются. Не копируйте старые тома. Перед переносом реальных данных нужны проверенные резервные копии БД, медиа и секретов. Хранилище archives для миграции 0013 не заменяет полный бэкап. Секреты создаются при первом запуске. Не публикуйте .runtime и содержимое томов.

Для диагностики восстановления пароля тестовые письма остаются в /app/.runtime/mail внутри web. Карта и поиск адресов используют внешние сервисы. Используйте вымышленные данные. Профиль config.stand предназначен только для локального HTTP. Для публикации потребуются HTTPS, рабочая почта, политика хранения и резервное копирование.

## Проверка изменений в репозитории

В архиве уже применены все изменения. Чтобы добавить только их к чистому коммиту 1518af0c9678ec121d0e364a9cfbd92d71f20a78, поместите файл justify.patch рядом с каталогом репозитория и выполните из корня репозитория

```powershell
git apply --check ../justify.patch
git apply ../justify.patch
```

Если проверка завершилась ошибкой, сверьте ревизию и локальные изменения. В .github/workflows/containers.yml предусмотрены проверки обоих стендов на Linux. Для ручного запуска workflow_dispatch файл должен присутствовать в основной ветке репозитория.
