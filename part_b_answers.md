# Part B - answers (computed by SQL; every query is shown)

Rules applied: net sales = invoices + credit notes (credit notes are negative); branch transfers are not sales; rows for non-dealers (internal depots) are excluded; FY = April-March; always by category (edge banding in metres, never mixed with sheets).

### Q1. Net sales value and quantity by category for FY 2025-26.

**Answer**

```
Net sales FY 2025-26 (invoices minus credit notes; branch transfers and internal-depot documents excluded), by category:
- ASA Acrotech: INR 1,29,88,400 | 4,738 sheets
- Acrylic ACRO+: INR 3,00,65,300 | 8,401 sheets
- Edge Banding: INR 46,35,840 | 1,92,540 metres
- Laminate: INR 2,66,94,950 | 20,973 sheets
- Plywood: INR 73,66,000 | 3,304 sheets
Total value across categories: INR 8,17,50,490 (rupees can be added; quantities are NOT added across categories - edge banding is in metres).
```

*Net sales by category (invoices + credit notes; branch transfers excluded)*

```sql
SELECT category, unit,
       ROUND(SUM(qty), 2)         AS net_qty,
       ROUND(SUM(amount_inr), 2)  AS net_sales_inr,
       ROUND(SUM(CASE WHEN doc_type = 'invoice' THEN amount_inr ELSE 0 END), 2)     AS invoices_inr,
       ROUND(SUM(CASE WHEN doc_type = 'credit_note' THEN amount_inr ELSE 0 END), 2) AS credit_notes_inr
FROM net_sales
WHERE doc_date BETWEEN '2025-04-01' AND '2026-03-31'
GROUP BY category, unit
ORDER BY category
```

```
category      | unit  | net_qty  | net_sales_inr | invoices_inr | credit_notes_inr
--------------+-------+----------+---------------+--------------+-----------------
ASA Acrotech  | sheet | 4,738    | 1,29,88,400   | 1,29,88,400  | 0               
Acrylic ACRO+ | sheet | 8,401    | 3,00,65,300   | 3,01,35,300  | -70,000         
Edge Banding  | metre | 1,92,540 | 46,35,840     | 46,44,500    | -8,660          
Laminate      | sheet | 20,973   | 2,66,94,950   | 2,67,69,800  | -74,850         
Plywood       | sheet | 3,304    | 73,66,000     | 74,01,400    | -35,400         
```

*Documents excluded from net sales (not real dealer sales)*

```sql
SELECT doc_type, dealer_id, COUNT(*) AS docs, ROUND(SUM(amount_inr),2) AS amount_inr
               FROM sales
               WHERE doc_date BETWEEN '2025-04-01' AND '2026-03-31'
                 AND (doc_type = 'branch_transfer' OR dealer_id NOT IN (SELECT dealer_id FROM dealers))
               GROUP BY doc_type, dealer_id ORDER BY doc_type, dealer_id
```

```
doc_type        | dealer_id | docs | amount_inr
----------------+-----------+------+-----------
branch_transfer | DEPOT-AHD | 9    | 10,19,300 
branch_transfer | DEPOT-DEL | 9    | 18,82,550 
credit_note     | DEPOT-AHD | 1    | -6,400    
```

### Q2. Top 5 dealers by net sales value in FY 2025-26.

**Answer**

```
Top 5 dealers by net sales value, FY 2025-26:
1. D011 Mahavir Ply & Hardware (Mumbai): INR 84,63,150
2. D002 Laxmi Laminates (Pune): INR 80,69,100
3. D005 Jay Ambe Ply Centre (Surat): INR 74,56,600
4. D007 Gupta Plywood Mart (Gurugram): INR 69,85,500
5. D006 Sharma Board House (Delhi): INR 68,40,800
(value in rupees can be ranked across categories; the second table gives each dealer's quantity per category and they are never added together.)
```

*Top 5 dealers by net sales value (rupees can be added across categories)*

```sql
SELECT d.dealer_id, d.dealer_name, d.city,
       ROUND(SUM(n.amount_inr), 2) AS net_sales_inr
FROM net_sales n JOIN dealers d ON d.dealer_id = n.dealer_id
WHERE n.doc_date BETWEEN '2025-04-01' AND '2026-03-31'
GROUP BY d.dealer_id, d.dealer_name, d.city
ORDER BY net_sales_inr DESC, d.dealer_id
LIMIT 5
```

```
dealer_id | dealer_name            | city     | net_sales_inr
----------+------------------------+----------+--------------
D011      | Mahavir Ply & Hardware | Mumbai   | 84,63,150    
D002      | Laxmi Laminates        | Pune     | 80,69,100    
D005      | Jay Ambe Ply Centre    | Surat    | 74,56,600    
D007      | Gupta Plywood Mart     | Gurugram | 69,85,500    
D006      | Sharma Board House     | Delhi    | 68,40,800    
```

*Same dealers split by category (quantities are NOT added across categories)*

```sql
SELECT n.dealer_id, n.category, n.unit,
       ROUND(SUM(n.qty), 2) AS net_qty, ROUND(SUM(n.amount_inr), 2) AS net_sales_inr
FROM net_sales n
WHERE n.doc_date BETWEEN '2025-04-01' AND '2026-03-31' AND n.dealer_id IN ('D011','D002','D005','D007','D006')
GROUP BY n.dealer_id, n.category, n.unit
ORDER BY n.dealer_id, n.category
```

```
dealer_id | category      | unit  | net_qty | net_sales_inr
----------+---------------+-------+---------+--------------
D002      | ASA Acrotech  | sheet | 572     | 15,75,400    
D002      | Acrylic ACRO+ | sheet | 981     | 35,56,000    
D002      | Edge Banding  | metre | 13,200  | 3,29,300     
D002      | Laminate      | sheet | 1,622   | 20,38,400    
D002      | Plywood       | sheet | 232     | 5,70,000     
D005      | ASA Acrotech  | sheet | 491     | 13,50,100    
D005      | Acrylic ACRO+ | sheet | 834     | 29,68,200    
D005      | Edge Banding  | metre | 17,050  | 4,02,100     
D005      | Laminate      | sheet | 1,626   | 20,57,500    
D005      | Plywood       | sheet | 306     | 6,78,700     
D006      | ASA Acrotech  | sheet | 288     | 7,75,200     
D006      | Acrylic ACRO+ | sheet | 766     | 27,36,600    
D006      | Edge Banding  | metre | 20,750  | 4,89,700     
D006      | Laminate      | sheet | 1,762   | 22,27,700    
D006      | Plywood       | sheet | 256     | 6,11,600     
D007      | ASA Acrotech  | sheet | 325     | 9,19,400     
D007      | Acrylic ACRO+ | sheet | 857     | 30,89,200    
D007      | Edge Banding  | metre | 15,850  | 3,81,200     
D007      | Laminate      | sheet | 1,496   | 19,19,200    
D007      | Plywood       | sheet | 326     | 6,76,500     
D011      | ASA Acrotech  | sheet | 522     | 14,46,300    
D011      | Acrylic ACRO+ | sheet | 838     | 31,06,400    
D011      | Edge Banding  | metre | 18,900  | 4,53,600     
D011      | Laminate      | sheet | 1,833   | 23,38,350    
D011      | Plywood       | sheet | 506     | 11,18,500    
```

### Q3. Which dealers have not bought anything on or after 1 September 2026?

**Answer**

```
3 of 12 dealers have NOT bought anything on or after 2026-09-01:
- D003 Om Sai Interiors Hub (Nashik), account credit_hold: last purchase 2026-08-12
- D010 Royal Surfaces (Vadodara), account inactive: last purchase 2026-08-13
- D012 New India Laminates (Jaipur), account active: last purchase 2026-08-25
```

*Dealers with no purchase (invoice) on or after 2026-09-01*

```sql
SELECT d.dealer_id, d.dealer_name, d.city, d.status AS account_status,
       MAX(CASE WHEN s.doc_type = 'invoice' THEN s.doc_date END) AS last_purchase_date
FROM dealers d LEFT JOIN sales s ON s.dealer_id = d.dealer_id
GROUP BY d.dealer_id, d.dealer_name, d.city, d.status
HAVING last_purchase_date IS NULL OR last_purchase_date < '2026-09-01'
ORDER BY d.dealer_id
```

```
dealer_id | dealer_name          | city     | account_status | last_purchase_date
----------+----------------------+----------+----------------+-------------------
D003      | Om Sai Interiors Hub | Nashik   | credit_hold    | 2026-08-12        
D010      | Royal Surfaces       | Vadodara | inactive       | 2026-08-13        
D012      | New India Laminates  | Jaipur   | active         | 2026-08-25        
```

### Q4. What is our profit margin on plywood?

**Answer**

```
The profit margin on plywood CANNOT be calculated from the data provided. Margin = (net sales - cost of goods sold) / net sales, and no file contains a cost or purchase price: sales.csv has only doc_no, doc_date, doc_type, dealer_id, state, item_code, category, qty, unit, amount_inr; catalogue.csv rate_inr is the selling rate. To compute it we need cost per sheet (or per item). What we can state is the revenue side, below - no margin figure is made up.
```

*Net sales by category (invoices + credit notes; branch transfers excluded)*

```sql
SELECT category, unit,
       ROUND(SUM(qty), 2)         AS net_qty,
       ROUND(SUM(amount_inr), 2)  AS net_sales_inr,
       ROUND(SUM(CASE WHEN doc_type = 'invoice' THEN amount_inr ELSE 0 END), 2)     AS invoices_inr,
       ROUND(SUM(CASE WHEN doc_type = 'credit_note' THEN amount_inr ELSE 0 END), 2) AS credit_notes_inr
FROM net_sales
WHERE doc_date BETWEEN '2025-04-01' AND '2026-11-30' AND category = 'Plywood'
GROUP BY category, unit
ORDER BY category
```

```
category | unit  | net_qty | net_sales_inr | invoices_inr | credit_notes_inr
---------+-------+---------+---------------+--------------+-----------------
Plywood  | sheet | 5,229   | 1,14,80,950   | 1,15,47,400  | -66,450         
```

**Notes**

- No period given - used all data (2025-04-01 to 2026-11-30).
- Not calculated: missing input = cost price per item.
