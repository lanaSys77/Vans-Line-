
/* 1. Retrieve all vans with their owners */
SELECT v.van_id, p.first_name, p.last_name
FROM Van v
JOIN Owner o ON v.owner_id = o.owner_id
JOIN Person p ON o.owner_id = p.person_id;

/* 2. Retrieve all vans with their warehouses */
SELECT v.van_id, w.warehouse_id
FROM Van v
JOIN Warehouse w ON v.van_id = w.van_id;

/* 3. Retrieve all products supplied by a specific supplier */
SELECT product_id, title, category, cost_price
FROM Product
WHERE supplier_id = 'P3';

/* 4. Retrieve all products available in a specific warehouse */
SELECT ws.warehouse_id, p.title, ws.qty_on_hand
FROM WarehouseStock ws
JOIN Product p ON ws.product_id = p.product_id
WHERE ws.warehouse_id = 'W_V1';

/* 5. Retrieve products with low stock */
SELECT warehouse_id, product_id, qty_on_hand, min_qty
FROM WarehouseStock
WHERE qty_on_hand <= min_qty;

/* 6. Retrieve all orders made by a specific customer */
SELECT order_id, order_date, status, total_amount
FROM CustOrder
WHERE customer_id = 'P2';

/* 7. Retrieve all orders for a specific van */
SELECT order_id, customer_id, order_date, total_amount
FROM CustOrder
WHERE van_id = 'V1';

/* 8. Retrieve order items with product details */
SELECT oi.order_id, p.title, oi.qty, oi.unit_price
FROM OrderItem oi
JOIN Product p ON oi.product_id = p.product_id;

/* 9. Retrieve total sales per van */
SELECT van_id, SUM(total_amount) AS total_sales
FROM CustOrder
GROUP BY van_id;

/* 10. Retrieve total sales per customer */
SELECT customer_id, SUM(total_amount) AS total_spent
FROM CustOrder
GROUP BY customer_id;

/* 11. Retrieve average order value per van */
SELECT van_id, AVG(total_amount) AS avg_order_value
FROM CustOrder
GROUP BY van_id;

/* 12. Retrieve total number of orders per van */
SELECT van_id, COUNT(*) AS total_orders
FROM CustOrder
GROUP BY van_id;

/* 13. Retrieve ratings with their related orders */
SELECT r.rating_id, r.score, r.comment, co.order_id
FROM Rating r
JOIN CustOrder co ON r.order_id = co.order_id;

/* 14. Retrieve average rating per van */
SELECT co.van_id, AVG(r.score) AS avg_rating
FROM Rating r
JOIN CustOrder co ON r.order_id = co.order_id
GROUP BY co.van_id;

/* 15. Retrieve all ratings for a specific van */
SELECT r.rating_id, r.score, r.comment
FROM Rating r
JOIN CustOrder co ON r.order_id = co.order_id
WHERE co.van_id = 'V1';

/* 16. Retrieve invoices for a specific van */
SELECT invoice_id, amount, status
FROM FeeInvoice
WHERE van_id = 'V1';

/* 17. Retrieve payments for a specific invoice */
SELECT payment_id, paid_on, amount, method
FROM Payment
WHERE invoice_id = 'INV1';

/* 18. Retrieve invoice-style order details (view) */
SELECT *
FROM InvoiceView;

/* 19. Retrieve customers who placed more than one order */
SELECT customer_id, COUNT(*) AS order_count
FROM CustOrder
GROUP BY customer_id
HAVING COUNT(*) > 1;

/* 20. Retrieve top-selling products */
SELECT p.title, SUM(oi.qty) AS total_sold
FROM OrderItem oi
JOIN Product p ON oi.product_id = p.product_id
GROUP BY p.title
ORDER BY total_sold DESC;
