"""Типы хранения FinanceLAN. Расчёты дат и импорт остаются в API сервиса."""
from config_defaults import FINANCELAN_CONFIG_DEFAULT
from .fields import Field, obj, text, integer, array, with_defaults

def money(**kwargs): return Field((int,float),minimum=0,**kwargs)
ID=text(required=True,nonempty=True)
PAYMENT=obj({'id':ID,'amount':money(required=True),'date':text(required=True),
             'note':text(default=''),'created':text(default='')})
TRANSACTION=obj({'id':ID,'type':text(required=True,values={'income','expense'}),
    'amount':money(required=True),'date':text(required=True),
    **{key:text(default='') for key in ('title','category','created','updated')}})
LOAN=obj({'id':ID,'type':text(values={'credit','mortgage','simple'}),
    'principal':money(required=True),'remaining':money(required=True),
    'annual_rate':money(),'payment':money(),'months':integer(minimum=0,maximum=1200),
    'due_day':integer(minimum=1,maximum=31),'status':text(values={'active','closed'}),
    'payments':array(PAYMENT,default=[],unique=lambda v:v['id']),
    **{key:text() for key in ('title','start_date','note','created','updated','next_due')},
    'progress':money()})
# Для зарезервированных списков пока нет операций создания, чтения, изменения и удаления. Сохраняем дополнительные поля.
RESERVED=obj({'title':text()})
DOCUMENT=with_defaults(obj({'company_name':text(),'currency':text(),
    'categories':array(text()),'transactions':array(TRANSACTION,unique=lambda v:v['id']),
    'loans':array(LOAN,unique=lambda v:v['id']),
    'subscriptions':array(RESERVED),'goals':array(RESERVED)}),FINANCELAN_CONFIG_DEFAULT)
