SELECT 'customers' AS table_name, COUNT(*) AS actual_rows, 29 AS expected_rows, COUNT(*) = 29 AS matches_source FROM northwind.`customers`
UNION ALL
SELECT 'employees' AS table_name, COUNT(*) AS actual_rows, 9 AS expected_rows, COUNT(*) = 9 AS matches_source FROM northwind.`employees`
UNION ALL
SELECT 'privileges' AS table_name, COUNT(*) AS actual_rows, 1 AS expected_rows, COUNT(*) = 1 AS matches_source FROM northwind.`privileges`
UNION ALL
SELECT 'employee_privileges' AS table_name, COUNT(*) AS actual_rows, 1 AS expected_rows, COUNT(*) = 1 AS matches_source FROM northwind.`employee_privileges`
UNION ALL
SELECT 'inventory_transaction_types' AS table_name, COUNT(*) AS actual_rows, 4 AS expected_rows, COUNT(*) = 4 AS matches_source FROM northwind.`inventory_transaction_types`
UNION ALL
SELECT 'shippers' AS table_name, COUNT(*) AS actual_rows, 3 AS expected_rows, COUNT(*) = 3 AS matches_source FROM northwind.`shippers`
UNION ALL
SELECT 'orders_tax_status' AS table_name, COUNT(*) AS actual_rows, 2 AS expected_rows, COUNT(*) = 2 AS matches_source FROM northwind.`orders_tax_status`
UNION ALL
SELECT 'orders_status' AS table_name, COUNT(*) AS actual_rows, 4 AS expected_rows, COUNT(*) = 4 AS matches_source FROM northwind.`orders_status`
UNION ALL
SELECT 'orders' AS table_name, COUNT(*) AS actual_rows, 48 AS expected_rows, COUNT(*) = 48 AS matches_source FROM northwind.`orders`
UNION ALL
SELECT 'products' AS table_name, COUNT(*) AS actual_rows, 45 AS expected_rows, COUNT(*) = 45 AS matches_source FROM northwind.`products`
UNION ALL
SELECT 'purchase_order_status' AS table_name, COUNT(*) AS actual_rows, 4 AS expected_rows, COUNT(*) = 4 AS matches_source FROM northwind.`purchase_order_status`
UNION ALL
SELECT 'suppliers' AS table_name, COUNT(*) AS actual_rows, 10 AS expected_rows, COUNT(*) = 10 AS matches_source FROM northwind.`suppliers`
UNION ALL
SELECT 'purchase_orders' AS table_name, COUNT(*) AS actual_rows, 28 AS expected_rows, COUNT(*) = 28 AS matches_source FROM northwind.`purchase_orders`
UNION ALL
SELECT 'inventory_transactions' AS table_name, COUNT(*) AS actual_rows, 102 AS expected_rows, COUNT(*) = 102 AS matches_source FROM northwind.`inventory_transactions`
UNION ALL
SELECT 'invoices' AS table_name, COUNT(*) AS actual_rows, 35 AS expected_rows, COUNT(*) = 35 AS matches_source FROM northwind.`invoices`
UNION ALL
SELECT 'order_details_status' AS table_name, COUNT(*) AS actual_rows, 6 AS expected_rows, COUNT(*) = 6 AS matches_source FROM northwind.`order_details_status`
UNION ALL
SELECT 'order_details' AS table_name, COUNT(*) AS actual_rows, 58 AS expected_rows, COUNT(*) = 58 AS matches_source FROM northwind.`order_details`
UNION ALL
SELECT 'purchase_order_details' AS table_name, COUNT(*) AS actual_rows, 55 AS expected_rows, COUNT(*) = 55 AS matches_source FROM northwind.`purchase_order_details`
UNION ALL
SELECT 'sales_reports' AS table_name, COUNT(*) AS actual_rows, 5 AS expected_rows, COUNT(*) = 5 AS matches_source FROM northwind.`sales_reports`
UNION ALL
SELECT 'strings' AS table_name, COUNT(*) AS actual_rows, 62 AS expected_rows, COUNT(*) = 62 AS matches_source FROM northwind.`strings`;

SELECT o.id AS order_id, c.company AS customer, p.product_name, od.quantity, od.unit_price
FROM northwind.orders o
JOIN northwind.customers c ON c.id = o.customer_id
JOIN northwind.order_details od ON od.order_id = o.id
JOIN northwind.products p ON p.id = od.product_id
WHERE o.id = 30
ORDER BY od.id;

SELECT COUNT(*) AS unicode_name_matches
FROM northwind.customers WHERE HEX(last_name) = '50C3A972657A2D4F6C61657461';

-- The source uses single-column foreign keys. Check imported references explicitly
-- because upstream disables FOREIGN_KEY_CHECKS while inserting its sample rows.
SET SESSION group_concat_max_len = 65535;
SELECT GROUP_CONCAT(CONCAT(
  'SELECT ', QUOTE(CONCAT(TABLE_NAME, '.', COLUMN_NAME)),
  ' AS relation_name, COUNT(*) AS orphan_rows FROM northwind.`', TABLE_NAME,
  '` c LEFT JOIN northwind.`', REFERENCED_TABLE_NAME,
  '` p ON c.`', COLUMN_NAME, '` = p.`', REFERENCED_COLUMN_NAME,
  '` WHERE c.`', COLUMN_NAME, '` IS NOT NULL AND p.`', REFERENCED_COLUMN_NAME, '` IS NULL'
) SEPARATOR ' UNION ALL ') INTO @reference_checks
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = 'northwind' AND REFERENCED_TABLE_SCHEMA = 'northwind';
PREPARE reference_check_statement FROM @reference_checks;
EXECUTE reference_check_statement;
DEALLOCATE PREPARE reference_check_statement;
