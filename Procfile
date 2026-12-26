release: python manage.py migrate --noinput && python manage.py create_demo_user
web: gunicorn ems.wsgi --bind 0.0.0.0:$PORT --log-file -
