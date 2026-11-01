# Northwind 测试数据

本地 MySQL 已导入 MyWind 示例数据，包含 20 张表、511 条记录，适合测试客户、订单、商品、库存流水、采购与供应商查询。

来源：[dalers/mywind](https://github.com/dalers/mywind)，固定提交 [0036c3ca2f2a010b77c7880a3b4badf85dbcfc7a](https://github.com/dalers/mywind/commit/0036c3ca2f2a010b77c7880a3b4badf85dbcfc7a)。原始 SQL、说明和 BSD-2-Clause 许可证保存在 `database/northwind/`。

## 连接

| 配置 | 值 |
| --- | --- |
| 地址 | `127.0.0.1` |
| 端口 | `3306`，与 `.env` 中 `MYSQL_PORT` 一致 |
| 数据库 | `northwind` |
| 只读账号 | `northwind_reader` |
| 密码 | 本地 `.env` 的 `MYSQL_NORTHWIND_PASSWORD` |
| 权限 | 仅 `northwind.*` 的 SELECT 权限 |
| 字符集 | `utf8mb4` |

应用数据库 `work1` 与样例业务数据库 `northwind` 独立。`work1_app` 只访问 `work1`；业务查询使用 `northwind_reader`。数据保存在原有 Docker 命名卷中。

## 主要数据

| 表 | 记录数 | 用途 |
| --- | ---: | --- |
| customers | 29 | 客户 |
| orders | 48 | 销售订单 |
| order_details | 58 | 订单明细 |
| products | 45 | 商品 |
| inventory_transactions | 102 | 库存流水 |
| purchase_orders | 28 | 采购订单 |
| purchase_order_details | 55 | 采购明细 |
| suppliers | 10 | 供应商 |
| employees | 9 | 员工 |
| invoices | 35 | 发票 |

其余为运输商、状态、权限及报表配置等辅助表。数量按源文件中的实际 INSERT 语句核对，原始注释中的历史数量不作为验收依据。

## 查询案例

查询 30 号订单对应的客户、商品与数量：

```sql
SELECT o.id AS order_id, c.company AS customer,
       p.product_name, od.quantity, od.unit_price
FROM northwind.orders o
JOIN northwind.customers c ON c.id = o.customer_id
JOIN northwind.order_details od ON od.order_id = o.id
JOIN northwind.products p ON p.id = od.product_id
WHERE o.id = 30
ORDER BY od.id;
```

结果应为 `Company AA`，包含 Beer（100）和 Dried Plums（30）两条商品明细。

可用自然语言测试：“查询 30 号订单的客户和商品”“查询某客户的所有订单”“查看商品的库存流水”。原样例使用数字订单 ID 和历史日期，没有项目 PRD 中的 `O1001` 编号、工单表或预设缺货验收分支；这些场景后续另行补充。库存流水需要结合交易类型解释，不能直接视为现存数量。

## 在新环境导入

先启动 MySQL，再从项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-Northwind.ps1
```

脚本只在 `northwind` 库和同名只读账号都不存在时执行；已有库时停止，不删除或覆盖。它将生成的只读密码保存在本地 `.env`，并打印逐表数量与关联查询结果。

使用的 `schema.mysql8.sql` 基于原始 `northwind.sql` 做了两项调整：移除 `DROP SCHEMA` 并要求新建数据库，统一库和表的字符集为 `utf8mb4`。原始文件保留用于溯源，请通过项目脚本导入。`verify.sql` 提供逐表数量、示例查询、Unicode 和外键关联检查。
