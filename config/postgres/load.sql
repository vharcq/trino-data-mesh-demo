-- The raw data, loaded from the CSV files of data/.
BEGIN;
DROP SCHEMA IF EXISTS music, sales, security CASCADE;
CREATE SCHEMA music; CREATE SCHEMA sales; CREATE SCHEMA security;
CREATE TABLE music.label  (label_id int PRIMARY KEY, label_name varchar NOT NULL);
CREATE TABLE music.artist (artist_id int PRIMARY KEY, artist_name varchar, label_id int REFERENCES music.label);
CREATE TABLE music.album  (album_id int PRIMARY KEY, album_title varchar, artist_id int REFERENCES music.artist);
CREATE TABLE music.track  (track_id int PRIMARY KEY, track_title varchar, album_id int REFERENCES music.album,
                           unit_price decimal(10,2), cost_price decimal(10,2));
CREATE TABLE sales.customer (customer_id int PRIMARY KEY, customer_name varchar, email varchar);
CREATE TABLE sales.invoice  (invoice_id int PRIMARY KEY, customer_id int REFERENCES sales.customer);
CREATE TABLE sales.invoice_line (line_id int PRIMARY KEY, invoice_id int REFERENCES sales.invoice, track_id int, quantity int);
-- who manages what: read by the policies, never published
CREATE TABLE security.buyer_label (username varchar, label_id int);
CREATE TABLE security.salesrep_customer (username varchar, customer_id int);
\copy music.label FROM 'label.csv' CSV HEADER
\copy music.artist FROM 'artist.csv' CSV HEADER
\copy music.album FROM 'album.csv' CSV HEADER
\copy music.track FROM 'track.csv' CSV HEADER
\copy sales.customer FROM 'customer.csv' CSV HEADER
\copy sales.invoice FROM 'invoice.csv' CSV HEADER
\copy sales.invoice_line FROM 'invoice_line.csv' CSV HEADER
\copy security.buyer_label FROM 'buyer_label.csv' CSV HEADER
\copy security.salesrep_customer FROM 'salesrep_customer.csv' CSV HEADER
COMMIT;
