export function hostState(d,up){
 if(!d.enabled)return {cls:'muted',grade:0,text:'暂停'}
 if(d.active?.length)return {cls:'amber',grade:2,text:'告警'}
 if(up(d))return {cls:'good',grade:1,text:'● 在线'}
 if(d.power_state==='scheduled_off'||(d.scheduled_off&&d.schedule_mode==='scheduled'))return {cls:'muted',grade:0,text:'计划关机'}
 if(d.power_state==='on_demand_off'||(d.scheduled_off&&d.schedule_mode==='on_demand'))return {cls:'muted',grade:0,text:'按需离线'}
 return {cls:'red',grade:3,text:'离线'}
}
