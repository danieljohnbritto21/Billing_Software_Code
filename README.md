# Food Shop Billing Management System

A full-stack restaurant and fast-food Point of Sale (POS) & Billing Management System built with **Python, Django, HTML5, CSS3, Vanilla JavaScript**, and **SQLite (local default) / PostgreSQL (production-ready)**.

## Implemented Features

- **Role-Based Authentication & Security**:
  - Custom `User` model (`admin` and `cashier` roles), Django password hashing, CSRF protection, session management, and IP+username login rate limiting.
  - Strict server-side authorization (`@admin_required`, `@staff_user_required`) preventing cashiers from accessing admin pages or other cashiers' bills.
  - System-wide `AuditLog` tracking logins, failed logins, catalog changes, cashier changes, settings updates, bill cancellations, and refunds.
- **Admin Dashboard & Management**:
  - Live database-driven summary cards (today's net sales, period net sales, GST collected, discounts, active products/categories/cashiers), payment-method breakdown, recent bills, and Today / 7 Days / This Month filters.
  - Full CRUD + activate/deactivate for **Categories**, **Products** (with server-validated prices and per-product GST rates), and **Cashiers**.
  - **Shop & GST Settings**: Configurable shop name, logo, address, phone, GSTIN, shop state, GST enable/disable toggle, cashier discount permission & max discount %, currency symbol, and receipt footer message.
- **Cashier POS & Order Management**:
  - Responsive 3-column POS interface (Categories | Searchable Products | Cart & Checkout).
  - Supports **Dine-in** (with required table number) and **Takeaway** orders.
  - Supports **Cash, UPI, Card, and Bank Transfer** with optional payment reference.
  - Authoritative server-side `Decimal` arithmetic for line totals, proportional discounts, intrastate **CGST + SGST**, and interstate **IGST**.
  - Atomic bill creation (`transaction.atomic()`), idempotency key duplicate prevention, concurrency-safe sequential bill numbers (`INV-YYYYMMDD-0001`), and immutable historical price/tax snapshots in `BillItem`.
- **80mm Thermal Receipt Printing**:
  - Print-optimized 80mm thermal layout (`@page { size: 80mm auto; margin: 0; }`) with shop logo, GSTIN, bill metadata, itemized GST, totals, payment mode, and reprint support.
- **Bill History, Cancellations, Refunds & Reports**:
  - Search and filter bills by bill number, table, date range, payment method, status, and cashier.
  - Admin bill cancellation (with mandatory reason) and partial/full refund processing.
  - Daily, Weekly, Monthly, and custom date-range sales & GST reports with **CSV export** (excluding cancelled bills and accounting for refunds).

---

## Installation & Setup

### 1. Prerequisites
- Python 3.11+
- (Optional for production) PostgreSQL 14+

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Environment Configuration
Copy `.env.example` to `.env`:
```bash
copy .env.example .env
```
By default, leaving `DATABASE_URL=` empty uses local **SQLite** (`db.sqlite3`).

To connect **PostgreSQL** instead, create a database and set `DATABASE_URL` in `.env`:
```env
DATABASE_URL=postgres://billing_user:billing_password@localhost:5432/food_shop_billing
```

### 4. Run Database Migrations
```bash
python manage.py migrate
```

### 5. Create an Admin Account
```bash
python manage.py createsuperuser
```
Follow the prompts to set username, email, and password. Superusers are automatically assigned the `Admin` role.

### 6. Run the Development Server
```bash
python manage.py runserver
```
Open `http://127.0.0.1:8000/` in your browser.

### 7. Create Cashier Accounts
1. Log in as **Admin**.
2. Go to **Cashiers → + Create Cashier** in the sidebar.
3. Enter username, name, employee code, and password.
4. Log out and sign in with the cashier credentials to open the POS screen.

---

## 80mm Thermal Printer Setup

1. Connect your 80mm USB/Bluetooth/LAN thermal receipt printer and install its OS driver.
2. Set the printer's default paper size to **80mm × Roll (or 80mm × 297mm / Continuous)** in Windows/macOS Printer Preferences.
3. When printing from Chrome or Edge:
   - Choose your thermal printer as the destination.
   - Set **Paper size** to `80mm` (or `Roll Paper 80 x 297 mm`).
   - Set **Margins** to `None`.
   - Disable **Headers and footers**.
4. Use `?autoprint=1` (automatically triggered from the POS checkout modal's **Print 80mm Receipt** button) for one-click printing.

---

## Running Automated Tests
```bash
python manage.py test -v 2
```

## Production Deployment Guidance
1. Set `DEBUG=False`, a strong `SECRET_KEY`, and your domain in `ALLOWED_HOSTS` in `.env`.
2. Configure `DATABASE_URL` to point to PostgreSQL.
3. Enable HTTPS flags: `SECURE_SSL_REDIRECT=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`.
4. Collect static files:
   ```bash
   python manage.py collectstatic --noinput
   ```
5. Serve the WSGI app behind Nginx/Caddy using Gunicorn (Linux) or Waitress/IIS (Windows):
   ```bash
   gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
   ```

## Current Scope & Limitations
- Inventory/stock deduction is intentionally omitted in v1 (as specified).
- Browser-based thermal printing relies on the OS print dialog (`window.print()`); silent raw ESC/POS printing without a browser dialog would require a local print bridge service.
