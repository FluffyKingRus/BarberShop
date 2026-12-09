# Prices from the supplied 2GIS screenshots; durations are provisional booking buffers.
def item(id,name,price,from_price,minutes,description):
    return dict(id=id,name=name,price=price,from_price=from_price,minutes=minutes,description=description)

MAIN = [
    item("haircut","Модельная стрижка",600,True,60,"Модельная стрижка, мытьё головы и укладка."),
    item("beard","Моделирование бороды",400,True,60,"Оформление формы и контуров бороды."),
    item("haircut_beard","Комплекс: стрижка + моделирование бороды",1000,True,60,"Стрижка и моделирование бороды."),
    item("child","Детская стрижка (от 5 лет)",600,True,60,"Стрижка для мальчиков от пяти лет."),
    item("clipper","Стрижка (1 насадка)",400,True,60,"Стрижка машинкой одной насадкой."),
]
EXTRAS = [
    item("styling","Укладка с мытьём головы",200,True,15,"Мытьё головы и укладка волос."),
    item("wax","Коррекция воском",250,False,15,"Удаление нежелательных волосков воском."),
    item("camouflage","Камуфляж волос (борода/голова)",850,True,30,"Помогает скрыть седину волос или бороды."),
    item("shave","Королевское бритьё",750,True,30,"Бритьё с использованием опасной бритвы."),
    item("peeling","Пилинг головы",200,False,15,"Очищение кожи головы."),
]
SERVICES={x["id"]:x["name"] for x in MAIN}
EXTRA_BY_ID={x["id"]:x for x in EXTRAS}
def quote(service, extras):
    if not isinstance(service,str) or service not in SERVICES:
        raise ValueError("Выберите услугу")
    if not isinstance(extras,list) or any(not isinstance(x,str) or x not in EXTRA_BY_ID for x in extras) or len(set(extras))!=len(extras):
        raise ValueError("Некорректные дополнительные услуги")
    if service=="haircut" and "styling" in extras:
        raise ValueError("Мытьё и укладка уже включены в модельную стрижку")
    main=next(x for x in MAIN if x["id"]==service)
    items=[main]+[EXTRA_BY_ID[x] for x in extras]
    minutes=sum(x["minutes"] for x in items)
    return dict(total=sum(x["price"] for x in items),from_price=any(x["from_price"] for x in items),duration_minutes=((minutes+29)//30)*30,items=items)
