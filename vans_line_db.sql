USE vans_line_db;

/* ========================= 
   0) Reset + Use DB
   ========================= */
DROP DATABASE IF EXISTS vans_line_db;
CREATE DATABASE vans_line_db;
USE vans_line_db;

/* =========================
   1) Base Tables (CREATE ORDER FIXED)
   ========================= */

DROP TABLE IF EXISTS Rating;
DROP TABLE IF EXISTS Payment;
DROP TABLE IF EXISTS FeeInvoice;
DROP TABLE IF EXISTS OrderItem;
DROP TABLE IF EXISTS CustOrder;
DROP TABLE IF EXISTS WarehouseStock;
DROP TABLE IF EXISTS Warehouse;
DROP TABLE IF EXISTS Van;
DROP TABLE IF EXISTS Product;
DROP TABLE IF EXISTS Supplier;
DROP TABLE IF EXISTS Customer;
DROP TABLE IF EXISTS Owner;
DROP TABLE IF EXISTS PersonPhone;
DROP TABLE IF EXISTS AppUser;
DROP TABLE IF EXISTS Person;

/* ---------- Person (Supertype) ---------- */
CREATE TABLE Person (
    person_id  VARCHAR(50) PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name  VARCHAR(50) NOT NULL,
    email      VARCHAR(100),
    street     VARCHAR(100),
    city       VARCHAR(50)
);

/* ---------- PersonPhone (1NF fix: multivalued phones) ---------- */
CREATE TABLE PersonPhone (
    person_id VARCHAR(50) NOT NULL,
    phone     VARCHAR(20) NOT NULL,
    PRIMARY KEY (person_id, phone),
    FOREIGN KEY (person_id) REFERENCES Person(person_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- Subtypes ---------- */
CREATE TABLE Owner (
    owner_id VARCHAR(50) PRIMARY KEY,
    FOREIGN KEY (owner_id) REFERENCES Person(person_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

CREATE TABLE Customer (
    customer_id VARCHAR(50) PRIMARY KEY,
    FOREIGN KEY (customer_id) REFERENCES Person(person_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

CREATE TABLE Supplier (
    supplier_id VARCHAR(50) PRIMARY KEY,
    FOREIGN KEY (supplier_id) REFERENCES Person(person_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- Van ---------- */
CREATE TABLE Van (
    van_id        VARCHAR(50) PRIMARY KEY,
    owner_id      VARCHAR(50) NOT NULL,
    plate_no      VARCHAR(20) NOT NULL,
    status        VARCHAR(30),
    cuisine_type  VARCHAR(50),
    permit_expiry DATE,
    FOREIGN KEY (owner_id) REFERENCES Owner(owner_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    UNIQUE (plate_no)
);

/* ---------- Warehouse (Van 1-1 Warehouse) ---------- */
CREATE TABLE Warehouse (
    warehouse_id VARCHAR(50) PRIMARY KEY,
    van_id       VARCHAR(50) NOT NULL,
    FOREIGN KEY (van_id) REFERENCES Van(van_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    UNIQUE (van_id)
);

/* ---------- Product ---------- */
CREATE TABLE Product (
    product_id   VARCHAR(50) PRIMARY KEY,
    supplier_id  VARCHAR(50) NOT NULL,
    category     VARCHAR(50),
    unit         VARCHAR(30),
    title        VARCHAR(100) NOT NULL,
    cost_price   DECIMAL(10,2),
    active       BOOLEAN DEFAULT TRUE,
    FOREIGN KEY (supplier_id) REFERENCES Supplier(supplier_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- WarehouseStock (FIFO batches) ---------- */
CREATE TABLE WarehouseStock (
    warehouse_id VARCHAR(50) NOT NULL,
    product_id   VARCHAR(50) NOT NULL,
    entry_date   DATE NOT NULL,     -- FIX: keep NOT NULL for PK stability
    qty_on_hand  INT DEFAULT 0,
    min_qty      INT DEFAULT 0,
    PRIMARY KEY (warehouse_id, product_id, entry_date),
    FOREIGN KEY (warehouse_id) REFERENCES Warehouse(warehouse_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    FOREIGN KEY (product_id) REFERENCES Product(product_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- CustOrder ---------- */
CREATE TABLE CustOrder (
    order_id      VARCHAR(50) PRIMARY KEY,
    customer_id   VARCHAR(50) NOT NULL,
    van_id        VARCHAR(50) NOT NULL,
    order_date    DATE,
    status        VARCHAR(30),
    total_amount  DECIMAL(10,2),
    FOREIGN KEY (customer_id) REFERENCES Customer(customer_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    FOREIGN KEY (van_id) REFERENCES Van(van_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- OrderItem ---------- */
CREATE TABLE OrderItem (
    order_id    VARCHAR(50) NOT NULL,
    product_id  VARCHAR(50) NOT NULL,
    qty         INT NOT NULL,
    unit_price  DECIMAL(10,2),
    PRIMARY KEY (order_id, product_id),
    FOREIGN KEY (order_id) REFERENCES CustOrder(order_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    FOREIGN KEY (product_id) REFERENCES Product(product_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- FeeInvoice ---------- */
CREATE TABLE FeeInvoice (
    invoice_id    VARCHAR(50) PRIMARY KEY,
    van_id        VARCHAR(50) NOT NULL,
    type          VARCHAR(30),
    period_start  DATE,
    period_end    DATE,
    amount        DECIMAL(10,2),
    status        VARCHAR(30),
    FOREIGN KEY (van_id) REFERENCES Van(van_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- Payment ---------- */
CREATE TABLE Payment (
    payment_id  VARCHAR(50) PRIMARY KEY,
    invoice_id  VARCHAR(50) NOT NULL,
    paid_on     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    amount      DECIMAL(10,2),
    method      VARCHAR(30),
    note        VARCHAR(255),
    FOREIGN KEY (invoice_id) REFERENCES FeeInvoice(invoice_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- Rating (3NF fix) ---------- */
CREATE TABLE Rating (
    rating_id  VARCHAR(50) PRIMARY KEY,
    order_id   VARCHAR(50) NOT NULL UNIQUE,
    score      INT NOT NULL,
    comment    VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CHECK (score BETWEEN 1 AND 5),
    FOREIGN KEY (order_id) REFERENCES CustOrder(order_id)
        ON DELETE CASCADE
        ON UPDATE CASCADE
);

/* ---------- AppUser ---------- */
CREATE TABLE AppUser (
  user_id        VARCHAR(50) PRIMARY KEY,
  person_id      VARCHAR(50) NOT NULL,
  role           VARCHAR(20) NOT NULL,
  login_email    VARCHAR(100) NOT NULL UNIQUE,
  password_hash  VARCHAR(255) NOT NULL,
  is_active      BOOLEAN DEFAULT TRUE,
  created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (person_id) REFERENCES Person(person_id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CHECK (role IN ('admin','owner','customer','supplier'))
);

/* =========================
   2) Sample Data
   ========================= */

INSERT INTO Person (person_id, first_name, last_name, email, street, city) VALUES
('A1','System','Admin','admin@vans.com',NULL,NULL),
('P1','Sadeen','Faqeeh','sadeen@mail.com','Main St','Jerusalem'),
('P2','Lana','Sayes','lana@mail.com','City Center','Nablus'),
('P3','Ahmad','Sabbah','ahmad@mail.com','Market St','Ramallah');

INSERT INTO PersonPhone (person_id, phone) VALUES
('P1', '0599000001'),
('P1', '0599000002'),
('P2', '0568000001'),
('P3', '0599111111'),
('P3', '0568222222');

INSERT INTO Owner (owner_id) VALUES ('P1');
INSERT INTO Customer (customer_id) VALUES ('P2');
INSERT INTO Supplier (supplier_id) VALUES ('P3');

INSERT INTO Van (van_id, owner_id, plate_no, status, cuisine_type, permit_expiry)
VALUES ('V1', 'P1', '123-ABC', 'Active', 'Street Food', '2026-01-01');

INSERT INTO Warehouse (warehouse_id, van_id)
VALUES ('W1', 'V1');

INSERT INTO Product (product_id, supplier_id, category, unit, title, cost_price, active)
VALUES
('PR1','P3','Food','piece','Burger',15,1),
('PR2','P3','Food','piece','Fries',7,1);

INSERT INTO WarehouseStock (warehouse_id, product_id, entry_date, qty_on_hand, min_qty)
VALUES
('W1','PR1','2025-12-10', 20, 5),
('W1','PR1','2025-12-15', 10, 5),
('W1','PR2','2025-12-10', 30, 10);

INSERT INTO CustOrder (order_id, customer_id, van_id, order_date, status, total_amount)
VALUES ('O1','P2','V1','2025-12-19','Pending',0);

INSERT INTO OrderItem (order_id, product_id, qty, unit_price)
VALUES
('O1','PR1',2,15),
('O1','PR2',1,7);

/* =========================
   3) Triggers (keep total_amount consistent)
   ========================= */
DROP TRIGGER IF EXISTS trg_update_order_total_ins;
DROP TRIGGER IF EXISTS trg_update_order_total_upd;
DROP TRIGGER IF EXISTS trg_update_order_total_del;

DELIMITER $$

-- FIX: INSERT trigger (your original logic)
CREATE TRIGGER trg_update_order_total_ins
AFTER INSERT ON OrderItem
FOR EACH ROW
BEGIN
  UPDATE CustOrder
  SET total_amount = (
    SELECT IFNULL(SUM(qty * unit_price), 0)
    FROM OrderItem
    WHERE order_id = NEW.order_id
  )
  WHERE order_id = NEW.order_id;
END$$

-- FIX: UPDATE trigger
CREATE TRIGGER trg_update_order_total_upd
AFTER UPDATE ON OrderItem
FOR EACH ROW
BEGIN
  UPDATE CustOrder
  SET total_amount = (
    SELECT IFNULL(SUM(qty * unit_price), 0)
    FROM OrderItem
    WHERE order_id = NEW.order_id
  )
  WHERE order_id = NEW.order_id;
END$$

-- FIX: DELETE trigger
CREATE TRIGGER trg_update_order_total_del
AFTER DELETE ON OrderItem
FOR EACH ROW
BEGIN
  UPDATE CustOrder
  SET total_amount = (
    SELECT IFNULL(SUM(qty * unit_price), 0)
    FROM OrderItem
    WHERE order_id = OLD.order_id
  )
  WHERE order_id = OLD.order_id;
END$$

DELIMITER ;

-- Recompute for sample
UPDATE CustOrder
SET total_amount = (
  SELECT IFNULL(SUM(qty * unit_price), 0)
  FROM OrderItem
  WHERE order_id='O1'
)
WHERE order_id='O1';

INSERT INTO Rating (rating_id, order_id, score, comment)
VALUES ('R1','O1',5,'Amazing food!');

/* =========================
   3.1) OPTIONAL FIX: enforce score range if CHECK not supported
   ========================= */
DROP TRIGGER IF EXISTS trg_rating_score_guard;
DELIMITER $$
CREATE TRIGGER trg_rating_score_guard
BEFORE INSERT ON Rating
FOR EACH ROW
BEGIN
  IF NEW.score < 1 OR NEW.score > 5 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Score must be between 1 and 5';
  END IF;
END$$
DELIMITER ;

/* =========================
   4) View
   ========================= */
DROP VIEW IF EXISTS InvoiceView;
CREATE VIEW InvoiceView AS
SELECT 
  co.order_id,
  co.order_date,
  c.customer_id,
  p.title,
  oi.qty,
  oi.unit_price,
  (oi.qty * oi.unit_price) AS line_total,
  co.total_amount
FROM CustOrder co
JOIN OrderItem oi ON co.order_id = oi.order_id
JOIN Product p ON oi.product_id = p.product_id
JOIN Customer c ON co.customer_id = c.customer_id;

/* =========================
   5) App User (DB user for Flask)
   ========================= */
CREATE USER IF NOT EXISTS 'vans_app'@'localhost' IDENTIFIED BY 'vans1234';
GRANT ALL PRIVILEGES ON vans_line_db.* TO 'vans_app'@'localhost';
FLUSH PRIVILEGES;

/* =========================
   6) Performance indexes (safe, no logic change)
   ========================= */
CREATE INDEX idx_order_customer ON CustOrder(customer_id);
CREATE INDEX idx_order_van ON CustOrder(van_id);
CREATE INDEX idx_item_product ON OrderItem(product_id);

/* =========================
   7) Quick Checks
   ========================= */
SELECT DATABASE();
SHOW TABLES;

SELECT * FROM Person;
SELECT * FROM Product;
SELECT * FROM WarehouseStock;
SELECT * FROM CustOrder;
SELECT * FROM OrderItem;
SELECT * FROM Rating;
SELECT * FROM InvoiceView;

SELECT login_email, role, is_active
FROM AppUser;

