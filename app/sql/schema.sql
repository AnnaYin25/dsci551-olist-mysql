CREATE TABLE CustomerRecords (
 customer_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
 customer_unique_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 customer_zip_code_prefix CHAR(5) NOT NULL,
 customer_city VARCHAR(100) NOT NULL,
 customer_state CHAR(2) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE Products (
 product_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
 product_category_name VARCHAR(100) NULL,
 product_category_name_english VARCHAR(100) NULL
) ENGINE=InnoDB;
CREATE TABLE Sellers (
 seller_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
 seller_zip_code_prefix CHAR(5) NOT NULL,
 seller_city VARCHAR(100) NOT NULL,
 seller_state CHAR(2) NOT NULL
) ENGINE=InnoDB;
CREATE TABLE Orders (
 order_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
 customer_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 order_status VARCHAR(20) NOT NULL,
 order_purchase_timestamp DATETIME NOT NULL,
 order_approved_at DATETIME NULL,
 order_delivered_carrier_date DATETIME NULL,
 order_delivered_customer_date DATETIME NULL,
 order_estimated_delivery_date DATETIME NOT NULL,
 UNIQUE KEY uq_orders_customer (customer_id),
 CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES CustomerRecords(customer_id)
) ENGINE=InnoDB;
CREATE TABLE OrderItems (
 order_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 order_item_id INT NOT NULL,
 product_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 seller_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 shipping_limit_date DATETIME NOT NULL,
 price DECIMAL(12,2) NOT NULL,
 freight_value DECIMAL(12,2) NOT NULL,
 PRIMARY KEY (order_id, order_item_id),
 KEY ix_items_product (product_id), KEY ix_items_seller (seller_id),
 CONSTRAINT fk_items_order FOREIGN KEY (order_id) REFERENCES Orders(order_id),
 CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES Products(product_id),
 CONSTRAINT fk_items_seller FOREIGN KEY (seller_id) REFERENCES Sellers(seller_id),
 CHECK (order_item_id > 0), CHECK (price >= 0), CHECK (freight_value >= 0)
) ENGINE=InnoDB;
CREATE TABLE Payments (
 order_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 payment_sequential INT NOT NULL,
 payment_type VARCHAR(30) NOT NULL,
 payment_installments INT NOT NULL,
 payment_value DECIMAL(12,2) NOT NULL,
 PRIMARY KEY (order_id, payment_sequential),
 CONSTRAINT fk_payments_order FOREIGN KEY (order_id) REFERENCES Orders(order_id),
 CHECK (payment_sequential > 0), CHECK (payment_installments >= 0), CHECK (payment_value >= 0)
) ENGINE=InnoDB;
