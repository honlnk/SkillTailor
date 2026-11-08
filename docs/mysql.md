# 本地 MySQL 开发环境

项目使用 Docker Compose 运行 MySQL 8.4。连接配置由项目根目录 `.env` 提供，密码不提交到版本控制。

## 启动

安装并启动 Docker Desktop，使用 WSL 2 后端。如果安装时启用了 Windows 功能并提示需要重启，先完成重启。

如果首次启动出现 `WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED`，且 WSL 和 Virtual Machine Platform 功能已经启用，需要重启 Windows 使这些组件生效，再运行下面的脚本。

如果出现 `HCS_E_HYPERV_NOT_INSTALLED` 或 Docker 提示无法检测到虚拟化，检查管理员 PowerShell 中 `bcdedit /enum '{current}'` 的 `hypervisorlaunchtype`。若为 `Off`，执行 `bcdedit /set '{current}' hypervisorlaunchtype Auto`，随后重启 Windows。WSL 组件启用和 Hyper-V 随系统启动是两个独立设置。

在项目根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Start-Database.ps1
```

该脚本启动 Docker Desktop、等待引擎可用、拉取镜像、启动 MySQL，并使用应用账号实际执行查询以验证连接。首次下载镜像需要联网。

若 `.env` 不存在，复制 `.env.example` 并为应用账号、root 分别设置不同的随机密码。

## 连接信息

| 配置 | 默认值 |
| --- | --- |
| 地址 | `127.0.0.1` |
| 端口 | `3306`，可通过 `.env` 的 `MYSQL_PORT` 调整 |
| 数据库 | `skilltailor` |
| 应用账号 | `skilltailor_app` |
| 密码 | 查看本地 `.env` 的 `MYSQL_PASSWORD` |
| 字符集 | `utf8mb4` |
| 容器内 MySQL 时区 | UTC |

MySQL 端口只绑定本机回环地址。后续同一 Compose 网络内的服务使用 `mysql:3306` 连接。数据库网关的完整 JDBC 地址可在 `.env` 中覆盖；若数据库已由其他 Compose 项目或独立容器提供，则改用宿主机地址，并在只重建网关时跳过依赖服务。

应用账号可读写 `skilltailor` 数据库，供后续应用开发与建表使用。已另外导入 `northwind` 业务样例库，并创建只拥有该库与合成演示库 SELECT 权限的 `northwind_reader` 账号，供业务查询与 DB2Rest 使用；具体资源范围仍由后端目录和授权规则限制。

样例库的连接说明、数据数量和查询案例见 [Northwind 测试数据](./northwind.md)。

## 常用操作

```powershell
docker compose ps
docker compose logs --tail 80 mysql
docker compose stop mysql
docker compose start mysql
```

Compose 首次创建内置数据库时，数据保存在命名卷 `skilltailor_mysql_data` 中，停止或重建容器会保留数据。不要执行 `docker compose down -v`，除非明确需要删除该环境的全部数据库数据。本机既有 MySQL 使用独立卷 `mysql-3306-data`，不由本项目 Compose 管理，也不要对其执行删除卷操作。

MySQL 镜像的初始化变量只在数据目录为空时生效；数据库已有数据后，修改 `.env` 不会自动修改数据库账号密码。

参考：[MySQL 官方镜像](https://hub.docker.com/_/mysql/)、[Docker Desktop Windows 安装文档](https://docs.docker.com/desktop/setup/install/windows-install/)。
