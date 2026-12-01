const HUB_DAY_START_HOUR = 7;
const HUB_NIGHT_START_HOUR = 23;

function updateHubDayCycle(){

    const image = document.getElementById(
        "hub-day-cycle-image"
    );

    if(!image){

        return;

    }

    const hour = new Date().getHours();
    const period =
        hour >= HUB_DAY_START_HOUR && hour < HUB_NIGHT_START_HOUR
            ? "day"
            : "night";

    if(image.dataset.period === period){

        return;

    }

    image.src = image.dataset[period];
    image.dataset.period = period;

}

updateHubDayCycle();
setInterval(updateHubDayCycle, 60000);
