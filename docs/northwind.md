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

可用自然语言测试：“查询 30 号订单的客户和商品”“查询某客户的所有订单”“查看商品的库存流水”。

## 与 PRD 演示场景的差距及 P01 处理方式

原样例使用数字订单 ID 和历史日期，与 PRD 演示场景存在以下差距，逐项记录并对应到开发计划 P01 的处理任务：

| 差距 | 现状 | P01 处理 |
| --- | --- | --- |
| PRD 示例订单号 `O1001` | northwind 订单主键为数字（如 30），无 `O` 前缀业务编号 | 作为合成订单业务编号处理：通过受控资源映射到固定订单或独立样例，映射关系、关联键、预期结果及与数字订单 30 的区别写入数据说明（P01-08） |
| 库存现存量 | 仅有 `inventory_transactions` 流水（102 条），需结合交易类型推断，无快照 | 在独立演示 schema 补充合成库存快照（明确单位、可用量口径与快照时间），不从流水直接推断现存量；提供有货/缺货用例（P01-07） |
| 工单 | 无工单表 | 在独立演示 schema 补充只读工单记录样例；可查询但不可创建（P01-07、P01-09） |
| 缺货验收分支 | 无预设缺货场景 | 由合成库存快照的缺货用例提供（P01-07） |

补充数据一律写入独立演示 schema，使用单独的幂等初始化脚本，不改写上游 Northwind 表结构，也不与应用库 `work1` 混用；配套独立受限读权限（P01-09）。

## 在新环境导入

先启动 MySQL，再从项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Import-Northwind.ps1
```

脚本只在 `northwind` 库和同名只读账号都不存在时执行；已有库时停止，不删除或覆盖。它将生成的只读密码保存在本地 `.env`，并打印逐表数量与关联查询结果。

使用的 `schema.mysql8.sql` 基于原始 `northwind.sql` 做了两项调整：移除 `DROP SCHEMA` 并要求新建数据库，统一库和表的字符集为 `utf8mb4`。原始文件保留用于溯源，请通过项目脚本导入。`verify.sql` 提供逐表数量、示例查询、Unicode 和外键关联检查。
