
# ServiceIQ

A full-stack restaurant management system designed to streamline inventory management, order processing, kitchen operations and sales reporting.

## Overview

ServiceIQ is a web application that I developed to address common operational challenges in restaurants and takeaways, including inaccurate stock management, inefficient communication between cashiers and kitchen staff, and limited visibility into sales performance.

The application provides a centralised platform where employees can perform their responsibilities through dedicated, role-based interfaces.

My focus throughout development was on backend architecture, database integrity, security, maintainability and real-world business requirements.

## Live Application

https://serviceiq-m03f.onrender.com

The application is deployed using Render and a cloud-hosted PostgreSQL database provided by Neon.

The hosting service uses a free instance, so the initial request may take longer following a period of inactivity.

## Application Screenshots

The following screenshots show the deployed application using fictional demonstration data.

### Inventory Management

![Inventory Dashboard](screenshots/inventory.png)

### Order Management

![Order Dashboard](screenshots/orders.png)

### Live Kitchen Dashboard

![Kitchen Dashboard](screenshots/kitchen.png)

### Sales Analytics

![Sales Analytics](screenshots/analytics.png)

### Employee Login

![Employee Login](screenshots/login.png)


## Core Features

### Inventory Management

- Create, view, update and delete products.
- Monitor product prices and available stock.
- Automatically deduct stock when orders are placed.
- Identify low-stock and out-of-stock products.
- Prevent deletion of products associated with historical orders.

### Order Management

- Create orders containing multiple products.
- Validate requested quantities against available stock.
- Calculate order totals automatically.
- Preserve historical prices independently of current product prices.
- Prevent incomplete orders through atomic database transactions.

### Live Kitchen Dashboard

- Display incoming orders without manually refreshing the page.
- Automatically update order tickets and status counters.
- Display connection status and retry failed requests.
- Manage orders through four stages:

  Pending → Preparing → Ready → Completed

- Remove completed orders from the active kitchen queue.

### Sales Analytics

- Total revenue.
- Daily revenue.
- Completed order count.
- Average order value.
- Daily sales breakdown.
- Product sales performance.

Revenue calculations exclude orders that have not been completed.

### Role-Based Access Control

| Feature | Manager | Cashier | Kitchen |
|---|---|---|---|
| View products | Yes | Yes | No |
| Manage products | Yes | No | No |
| Create orders | Yes | Yes | No |
| View order dashboard | Yes | Yes | No |
| View kitchen dashboard | Yes | No | Yes |
| Update order status | Yes | No | Yes |
| View sales analytics | Yes | No | No |

A separate superuser account provides administrative access.

Permissions are enforced on the server rather than relying solely on hidden navigation elements.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| Django | Web application framework |
| PostgreSQL | Relational database |
| Django ORM | Database interaction |
| HTML | Page structure |
| CSS | Responsive user interface |
| JavaScript | Live kitchen updates |
| JSON | API communication |
| Git and GitHub | Version control |
| Gunicorn | Production WSGI server |
| WhiteNoise | Static file serving |
| Render | Application hosting |
| Neon | Cloud PostgreSQL hosting |

## System Architecture

ServiceIQ follows Django's Model-View-Template architecture with a dedicated service layer for order creation.

```mermaid
flowchart TD
    A[Browser] --> B[Django URL Router]
    B --> C[Authentication and Authorization]
    C --> D[Views]
    D --> E[Service Layer]
    D --> F[Django ORM]
    E --> F
    F --> G[(PostgreSQL)]
    D --> H[HTML Templates]
    D --> I[JSON API]
    H --> A
    I --> A
```

### Models

Define the database structure, relationships and model-level behaviour.

### Views

Handle HTTP requests, validate input, coordinate application logic and return HTML or JSON responses.

### Templates

Provide the user interface using Django template inheritance and reusable components.

### Service Layer

Centralises order creation logic so that both the web interface and the API use the same business rules.

This reduces duplication and improves maintainability and testability.

## Database Design

The core database consists of three business entities: Product, Order and OrderItem.

```mermaid
erDiagram
    ORDER ||--o{ ORDER_ITEM : contains
    PRODUCT ||--o{ ORDER_ITEM : references

    PRODUCT {
        int id PK
        string name
        decimal price
        int stock
    }

    ORDER {
        int id PK
        string status
        datetime created_at
    }

    ORDER_ITEM {
        int id PK
        int order_id FK
        int product_id FK
        int quantity
        decimal unit_price
    }
```

### Database Relationships

An order can contain multiple order items, and each order item references a product.

OrderItem acts as an intermediary entity between orders and products while storing additional information such as quantity and historical unit price.

### Historical Pricing

Each order item stores a snapshot of the product price at the time of purchase.

Changing a product's current price therefore does not alter the value of existing orders.

### Referential Integrity

Cascade deletion removes associated order items when an order is deleted.

Protected deletion prevents products referenced by existing orders from being removed, preserving historical records.

## Data Integrity and Concurrency

### Atomic Transactions

Order creation uses Django's `transaction.atomic()` to ensure that order creation, order item creation and stock deduction are treated as a single database transaction.

If an operation fails and the transaction is rolled back, partial changes are not committed.

### Row-Level Locking

PostgreSQL row-level locking is implemented using `select_for_update()`.

Product records are locked during order creation to prevent concurrent requests from purchasing the same available stock incorrectly.

Products are processed in a consistent order to reduce the risk of database deadlocks.

### Input Validation

The application validates:

- Positive integer quantities.
- Product existence.
- Available stock.
- Empty orders.
- Invalid JSON requests.
- Duplicate product quantities within API requests.

Monetary calculations use Python's Decimal type to avoid floating-point precision errors.

## API Endpoints

ServiceIQ provides JSON endpoints alongside its traditional web interface.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/` | API entry point |
| GET | `/api/products/` | Retrieve products |
| GET | `/api/orders/` | Retrieve orders |
| GET | `/api/orders/<id>/` | Retrieve a specific order |
| POST | `/api/orders/create/` | Create an order |
| GET | `/api/kitchen/` | Retrieve active kitchen orders |

API access is restricted according to employee roles.

### Example Order Request

```json
{
    "items": [
        {
            "product_id": 1,
            "quantity": 2
        },
        {
            "product_id": 2,
            "quantity": 1
        }
    ]
}
```

### Example Successful Response

```json
{
    "message": "Order created successfully",
    "order_id": 1,
    "status": "pending",
    "total": "20.97"
}
```

The total shown is illustrative and depends on the selected products and their prices.

The order creation endpoint uses session authentication and requires valid CSRF protection.

### HTTP Status Codes

| Status | Meaning |
|---|---|
| 200 | Successful request |
| 201 | Order created |
| 400 | Invalid input or insufficient stock |
| 401 | Authentication required |
| 403 | Access denied |
| 404 | Resource not found |
| 405 | HTTP method not allowed |

## Live Kitchen Updates

The kitchen dashboard uses asynchronous JavaScript requests to retrieve active orders from the kitchen API approximately every five seconds.

The interface compares incoming order data with the previously retrieved data and updates order tickets when changes are detected.

The implementation includes:

- Asynchronous requests using the Fetch API.
- Dynamic DOM updates.
- Automatic status counter updates.
- Connection failure handling.
- Automatic retry behaviour.
- Protection against duplicate form submissions within the interface.

Polling was selected as a straightforward approach suitable for the current scale of the application.

WebSockets could be introduced in a future version to provide event-driven updates.

## Security

Security measures implemented throughout the application include:

- Django authentication and password hashing.
- Role-based authorization decorators.
- Server-side permission checks.
- CSRF protection.
- Server-side input validation.
- Environment-based secret management.
- Production debug mode disabled.
- Restricted allowed hosts.
- HTTPS redirection.
- Secure session and CSRF cookies.
- Protected historical database records.

Sensitive configuration is excluded from version control.

## Automated Testing

The project contains 54 automated tests that passed during local PostgreSQL testing.

The test suite covers:

- Order creation.
- Stock deduction.
- Insufficient stock handling.
- Transaction rollback.
- Historical pricing.
- Order status transitions.
- Sales calculations.
- API responses.
- Authentication and authorization.
- CSRF protection.
- Protected product deletion.
- Kitchen API functionality.
- Concurrent order creation.

Run the test suite using:

```bash
python manage.py test
```

Manual production testing was also performed to verify authentication, order creation, inventory updates, live kitchen updates, order completion, sales reporting and restricted page access.

## Deployment

The production application uses Render for application hosting and Neon for PostgreSQL database hosting.

```mermaid
flowchart LR
    A[User Browser] -->|HTTPS| B[Render]
    B --> C[Gunicorn]
    C --> D[Django]
    D -->|Encrypted Connection| E[(Neon PostgreSQL)]
    D --> F[WhiteNoise Static Files]
```

The deployment process installs dependencies, collects static files, applies database migrations and starts Gunicorn.

Development and production databases are kept separate to prevent local development activities from affecting production records.

## Local Installation

### Prerequisites

- Python
- PostgreSQL
- Git

### 1. Clone the repository

```bash
git clone https://github.com/hadim05/ServiceIQ.git
cd ServiceIQ
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate the environment on Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS:

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure PostgreSQL

Create a local PostgreSQL database and a database user with the necessary permissions.

Create a `.env` file in the project root:

```env
SECRET_KEY=your_generated_secret_key
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1

DB_NAME=serviceiq
DB_USER=serviceiq_user
DB_PASSWORD=your_database_password
DB_HOST=localhost
DB_PORT=5432
```

Generate a Django secret key using:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Never commit the `.env` file to version control.

### 5. Apply database migrations

```bash
python manage.py migrate
```

### 6. Create an administrator

```bash
python manage.py createsuperuser
```

### 7. Start the development server

```bash
python manage.py runserver
```

Open:

http://127.0.0.1:8000/

### 8. Configure employee roles

Using the Django administration panel, create the following groups:

- Manager
- Cashier
- Kitchen

Create employee accounts and assign each account to the appropriate group.

Products can be added through the application using a Manager or superuser account.

## Future Improvements

Potential extensions include:

- WebSocket-based kitchen updates.
- Inventory demand forecasting using machine learning.
- Supplier and purchase order management.
- Order cancellation and stock restoration.
- Employee activity and audit logs.
- Automated continuous integration pipelines.
- Pagination for larger datasets.
- Automated browser-based testing.
- Improved handling of concurrent order status updates.

## What I Learned

Developing ServiceIQ strengthened my understanding of full-stack software engineering beyond basic CRUD functionality.

In particular, I gained practical experience with relational database design, transaction management, concurrency control, reusable business logic, authentication, authorization, API development, automated testing and cloud deployment.

The project also helped me understand the importance of separating development and production environments and designing applications around real-world business requirements.

## Author

**Hadi Mahmoud**

BSc (Hons) Software Engineering

University of Huddersfield

GitHub: https://github.com/hadim05
