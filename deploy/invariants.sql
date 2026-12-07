-- Empreintes des données sensibles (soldes, rechargements, consommations, cotisations…).
-- À lancer avant et après la migration : les deux sorties doivent être identiques, sauf la ligne
-- « paymentmethods 4:Chèque » (désactivé par preferences/0025).
-- Usage : sudo mysql -N --default-character-set=utf8mb4 coopeV3 < deploy/invariants.sql > avant.txt

SET SESSION group_concat_max_len = 1073741824;
SELECT 'profiles', COUNT(*), SUM(credit), SUM(debit), SUM(credit-debit), SUM(alcohol), MD5(GROUP_CONCAT(CONCAT_WS(':',id,user_id,credit,debit,IFNULL(alcohol,''),IFNULL(cotisationEnd,'')) ORDER BY id)) FROM users_profile;
SELECT 'users', COUNT(*), SUM(is_active), MD5(GROUP_CONCAT(CONCAT_WS(':',id,username,email,password,is_active) ORDER BY id)), '', '', '' FROM auth_user;
SELECT 'reloads', COUNT(*), SUM(amount), MD5(GROUP_CONCAT(CONCAT_WS(':',id,amount,date,PaymentMethod_id,customer_id,coopeman_id) ORDER BY id)), '', '', '' FROM gestion_reload;
SELECT 'conshist', COUNT(*), SUM(amount), SUM(quantity), MD5(GROUP_CONCAT(CONCAT_WS(':',id,amount,quantity,date,paymentMethod_id,customer_id,product_id) ORDER BY id)), '', '' FROM gestion_consumptionhistory;
SELECT 'menuhist', COUNT(*), SUM(amount), SUM(quantity), MD5(GROUP_CONCAT(CONCAT_WS(':',id,amount,quantity,paymentMethod_id,customer_id,menu_id) ORDER BY id)), '', '' FROM gestion_menuhistory;
SELECT 'cotishist', COUNT(*), SUM(amount), MD5(GROUP_CONCAT(CONCAT_WS(':',id,amount,paymentDate,endDate,paymentMethod_id,user_id) ORDER BY id)), '', '', '' FROM users_cotisationhistory;
SELECT 'consumption', COUNT(*), SUM(quantity), MD5(GROUP_CONCAT(CONCAT_WS(':',id,quantity,customer_id,product_id) ORDER BY id)), '', '', '' FROM gestion_consumption;
SELECT 'refunds', COUNT(*), SUM(amount), MD5(GROUP_CONCAT(CONCAT_WS(':',id,amount,date,customer_id) ORDER BY id)), '', '', '' FROM gestion_refund;
SELECT 'products', COUNT(*), SUM(amount), MD5(GROUP_CONCAT(CONCAT_WS(':',id,name,amount,is_active,volume,deg,category_id) ORDER BY id)), '', '', '' FROM gestion_product;
SELECT 'menus', COUNT(*), SUM(amount), MD5(GROUP_CONCAT(CONCAT_WS(':',id,name,amount,is_active) ORDER BY id)), '', '', '' FROM gestion_menu;
SELECT 'paymentmethods', CONCAT_WS(':',id,name,is_active,is_usable_in_cotisation,is_usable_in_reload,affect_balance), '', '', '', '', '' FROM preferences_paymentmethod ORDER BY id;
SELECT 'histprofile', COUNT(*), '', '', '', '', '' FROM users_historicalprofile;
SELECT 'groups_perms', COUNT(*), MD5(GROUP_CONCAT(CONCAT_WS(':',group_id,permission_id) ORDER BY id)), '', '', '', '' FROM auth_group_permissions;
