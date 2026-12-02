/* Все настройки — здесь. Интернет и сервер не нужны. */
window.HubChristmasDefaults = {
  enabled: true,
  bottomEdge: false, // Нижняя гирлянда и мишура; сверху и по бокам остаются
  seasonOnly: true,
  season: { start: '10-01', end: '01-15' }, // MM-DD, обе даты включены
  respectReducedMotion: true,
  snow: {
    enabled: true,
    amount: 115,      // Плотность: 0–240, масштабируется под размер окна
    speed: 0.8,       // 0.2–3
    size: 1,          // 0.4–2.5
    opacity: 0.65     // 0–1
  },
  garland: {
    enabled: true,
    // Режимы: random, steady, flow, chase, twinkle, blink, wave
    // random выбирает один из шести режимов при каждом открытии.
    mode: 'random',
    speed: 0.8,       // 0.2–3; резкое мигание дополнительно ограничено
    brightness: 0.8,  // 0–1
    spacing: 48,      // Расстояние между лампами: 32–80 px
    inset: 18         // Отступ провода от краёв окна: 12–36 px
  },
  tinsel: {
    enabled: true,
    opacity: 0.9,     // 0–1
    thickness: 38,    // Толщина пушистой ленты: 18–64 px
    density: 1.3      // Плотность ворса: 0.5–2
  }
};
