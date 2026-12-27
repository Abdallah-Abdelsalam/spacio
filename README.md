# Spacio – Coworking Space Management

Django 5 app for rooms, customers, sessions, reservations, and billing.

## Setup

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    python manage.py makemigrations
    python manage.py migrate
    python manage.py createsuperuser
    python manage.py runserver

Login at http://127.0.0.1:8000/accounts/login/

## Tests

    python manage.py test apps
