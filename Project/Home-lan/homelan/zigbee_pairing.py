"""Ограниченные сеансы сопряжения. До закрытия ждём завершения опроса устройства и обмена ключами."""
from copy import deepcopy
import re
from uuid import uuid4
from .models import HomeError

KEY_EXCHANGE_SECONDS = 30
INTERVIEW_SECONDS = 120
ACTIVE_STATES = {'open', 'interviewing', 'settling'}


class ZigbeePairing:
    def __init__(self, adapter):
        self.adapter=adapter;self.state={'status':'unknown','remaining':0}
        self.pending=None;self.deadline=0;self.selected=None;self.baseline=set();self.retry_at=0
        self.finish_at=0

    def required(self):return self.adapter.core.store.runtime()['zigbee_pairing']['must_close']

    def mark(self, required):
        self.adapter.core.store.update_runtime(lambda doc:doc['zigbee_pairing'].update(must_close=required))

    def public(self):
        result=deepcopy(self.state)
        if result['status'] in ACTIVE_STATES:
            deadline=min(self.deadline,self.finish_at) if self.finish_at else self.deadline
            result['remaining']=max(0,int(deadline-self.adapter.clock()))
            if not result['remaining']:result['status']='closing'
        result['close_required']=self.required()
        return result

    def request(self, seconds):
        a=self.adapter
        if type(seconds) is not int or not 0<=seconds<=254:raise HomeError('Добавление: от0 до254 секунд')
        if seconds and (self.pending or self.required()):raise HomeError('Сначала дождитесь закрытия предыдущего добавления','BUSY',409)
        if seconds and not a.ready:raise HomeError('Zigbee-сеть не готова','UNAVAILABLE',409)
        if not a.mqtt:raise HomeError('Нет связи с MQTT','UNAVAILABLE',409)
        if not seconds and self.pending and self.pending['seconds']==0:return self.public()
        try:self.mark(True)
        except Exception:
            if seconds:raise
            # Повреждённое состояние не должно мешать безопасному запросу закрытия сети.
        if seconds:
            self.selected=None;self.baseline={d['source_id'] for d in a.devices.values()}
            self.deadline=a.clock()+seconds;self.finish_at=0
        identity=uuid4().hex
        self.pending=dict(id=identity,seconds=seconds,deadline=a.clock()+15)
        self.state={'status':'pending' if seconds else 'closing','remaining':0}
        try:a._publish('bridge/request/permit_join',{'time':seconds,'transaction':identity})
        except Exception:
            self.pending=None;self.retry_at=a.clock()+2
            self.state={'status':'closing','remaining':0,'error':'Не удалось подтвердить закрытие; повторим после восстановления связи'}
            if seconds:raise HomeError('Не удалось открыть добавление','UNAVAILABLE',409)
        return self.public()

    def response(self, data, retained):
        request=self.pending
        if retained or not isinstance(data,dict) or not request or data.get('transaction')!=request['id']:return
        if self.adapter.clock()>=request['deadline']:return
        self.pending=None
        if data.get('status')!='ok':
            self.state={'status':'closing','remaining':0,'error':'Zigbee2MQTT не подтвердил запрос; закрываем добавление'}
            self.retry_at=self.adapter.clock()+2;return
        if request['seconds']:
            # Устройство может присоединиться до подтверждения открытия. Сохраняем фазу завершения присоединения.
            if not self.selected:self.state={'status':'open','remaining':request['seconds']}
        else:
            self.mark(False);self.state={'status':'closed','remaining':0};self.retry_at=0

    def info(self, data, retained):
        if retained or not isinstance(data,dict) or data.get('permit_join') is not False:return
        if self.pending and self.pending['seconds']>0:return # Устаревшее состояние до открытия не подтверждает закрытие.
        if self.state['status'] in ACTIVE_STATES:return # Закрытие привязано к нашей транзакции. Старые данные не отменяют сеанс.
        self.mark(False);self.pending=None;self.state={'status':'closed','remaining':0}

    def joined(self, data, retained):
        if retained or not isinstance(data,dict) or data.get('type') not in {'device_joined','device_interview','device_leave'}:return
        payload=data.get('data');source=payload.get('ieee_address') if isinstance(payload,dict) else None
        if not isinstance(source,str) or not re.fullmatch(r'0x[0-9a-fA-F]{16}',source):return
        source=source.lower()
        if data['type']=='device_leave':
            if source==self.selected and self.state['status'] in ACTIVE_STATES:self.request(0)
            return
        if data['type']=='device_interview' and source in self.baseline and source!=self.selected:return
        self.consume(source)
        if source!=self.selected or self.state['status'] not in ACTIVE_STATES:return
        if data['type']=='device_interview':
            if payload.get('status')=='successful':self.completed()
            elif payload.get('status')=='failed':self.request(0)

    def registry(self, descriptors, retained):
        if retained:return
        for device in descriptors:
            if device['source_id']==self.selected or not self.selected and device['source_id'] not in self.baseline:
                self.consume(device['source_id'])
                if device['source_id']==self.selected and device.get('metadata',{}).get('interview_state')=='SUCCESSFUL':
                    self.completed()
                if self.selected:break

    def consume(self, source):
        opening=self.pending and self.pending['seconds']>0
        if self.selected or not (opening or self.state['status']=='open'):return
        self.selected=source
        self.state={'status':'interviewing','remaining':0}
        self.finish_at=min(self.deadline,self.adapter.clock()+INTERVIEW_SECONDS)

    def completed(self):
        if self.state['status']!='interviewing':return
        # У Ember закрытие permit_join сбрасывает временные ключи. Успешный опрос устройства
        # сам по себе не подтверждает завершение обмена ключом с Trust Center.
        self.state={'status':'settling','remaining':0}
        self.finish_at=min(self.deadline,self.adapter.clock()+KEY_EXCHANGE_SECONDS)

    def disconnected(self):
        self.pending=None;self.retry_at=0;self.finish_at=0
        self.state={'status':'unknown','remaining':0}

    def tick(self):
        now=self.adapter.clock()
        if self.pending and now>=self.pending['deadline']:
            self.pending=None;self.retry_at=now+2
            self.state={'status':'closing','remaining':0,'error':'Закрытие не подтверждено; повторим запрос'}
        deadline=min(self.deadline,self.finish_at) if self.finish_at else self.deadline
        if self.state['status'] in ACTIVE_STATES and now>=deadline:
            self.pending=None;self.state={'status':'closing','remaining':0};self.retry_at=0
        if self.required() and self.adapter.mqtt and not self.pending and self.state['status'] not in ACTIVE_STATES and now>=self.retry_at:
            self.request(0)
