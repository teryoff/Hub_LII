"""Свежие события движения выбранной локальной камеры CamLAN без повтора старых событий."""
from camera_motion import camera_sources, latest_motion
from .scenario_store import version
from schemas.home_scenarios import triggers


class CameraTriggers:
    def __init__(self,engine):
        self.engine=engine
        self.seen={}
        self.next_check=0
        self.error=''

    def tick(self,config):
        engine=self.engine
        scenarios=[(scenario,index,trigger) for scenario in config['scenarios'] if scenario['enabled']
                   for index,trigger in enumerate(triggers(scenario)) if trigger['type']=='camera_motion']
        current_ids={scenario['id'] if index==0 else scenario['id']+':'+str(index) for scenario,index,_ in scenarios}
        self.seen={key:value for key,value in self.seen.items() if key in current_ids}
        if not scenarios or engine.timer()<self.next_check:
            return
        self.next_check=engine.timer()+1
        try:
            sources={camera['id'] for camera in camera_sources() if camera['detection_enabled']}
            events=latest_motion()
        except Exception as error:
            self.error='Не удалось получить движение камер CamLAN'
            engine.core.diagnostics.changed('camera-motion','error',type(error).__name__)
            return
        self.error=''
        engine.core.diagnostics.recovered('camera-motion')
        for scenario,index,trigger in scenarios:
            key=scenario['id'] if index==0 else scenario['id']+':'+str(index)
            camera_id=trigger['camera_id']
            event=events.get(camera_id,{})
            event_id=event.get('event_id','')
            digest=version(scenario)
            previous=self.seen.get(key)
            self.seen[key]=(digest,event_id)
            if previous is None or previous[0]!=digest or previous[1]==event_id or not event_id:
                continue
            if camera_id not in sources or not 0<=engine.core.clock()-event['occurred_at']<=5:
                continue
            engine._automatic(scenario,event_id,trigger)
