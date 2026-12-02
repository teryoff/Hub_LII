"""Сообщаем о повреждённом конфиге как об ошибке, которую можно устранить. Пустой успешный ответ скрывал бы проблему."""
from flask import g, jsonify, redirect, request
from config_errors import JsonStructureError, ConfigReadError
from user_storage import UserConfigUnavailable

def install_config_errors(app):
    def invalid_config(error):
        message = str(error)
        if request.path.startswith('/api/'):
            return jsonify(error=message, code='CONFIG_INVALID'), 503
        return message, 503, {'Content-Type':'text/plain; charset=utf-8'}
    app.register_error_handler(JsonStructureError, invalid_config)
    app.register_error_handler(ConfigReadError, invalid_config)
    def removed_account(error):
        from service_addresses import service_url
        g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'account_deleted'}
        login_url = service_url('hub', '/login')
        if request.path.startswith('/api/'):
            return jsonify(error='Аккаунт удалён или недоступен', code='account_deleted', login_url=login_url), 401
        return redirect(login_url)
    app.register_error_handler(UserConfigUnavailable, removed_account)
