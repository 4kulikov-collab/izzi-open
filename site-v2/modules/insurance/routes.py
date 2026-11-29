# Маршруты модуля «Страховка». Ядро их не знает: реестр подключает router из __init__.py.
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get('/insurance', response_class=HTMLResponse)
async def insurance_page(request: Request):
    # Движок шаблонов ядро кладёт в request.state.jinja, поэтому модуль не импортирует app.py.
    # Заявка уходит в общий POST /lead с source=service-insurance — отдельная обработка не нужна.
    return request.state.jinja.TemplateResponse(request, 'insurance.html', {
        'user': request.state.user,
        'today': date.today().isoformat(),
    })
