// Layer of the soundings of an analysis (occultations, limb scans, and
// reflections): a dot at the representative point of each, in the color of its
// instrument, which appears at its time as the clock advances.

import { defaultInstrumentColor } from "./design-state.js";
import { viewer } from "./viewer.js";

// height (meters) of the dots, over the points and cells of the region
const HEIGHT = 5000;

// Gets the color of each source of soundings of a result: that of its
// instrument, or the default derived from the satellite's color.
function sourceColors(result) {
  return _.map(result.soundings.sources, function(source) {
    const track = _.find(result.tracks.tracks, { name: source.satellite });
    const instruments = track ? track.instruments : [];
    const index = Math.max(0, _.findIndex(instruments, { name: source.instrument }));
    return (instruments[index] && instruments[index].color) ||
      defaultInstrumentColor(result.colors[source.satellite] || "#ffffff", index, instruments.length);
  });
}

export class SoundingLayer {
  constructor(result) {
    const soundings = result.soundings;
    const colors = _.map(sourceColors(result), function(color) { return Cesium.Color.fromCssColorString(color); });
    this.epoch = Cesium.JulianDate.fromIso8601(soundings.epoch);
    this.times = soundings.time;
    this.collection = viewer.scene.primitives.add(new Cesium.PointPrimitiveCollection());
    this.points = _.map(soundings.time, (time, i) => this.collection.add({
      position: Cesium.Cartesian3.fromDegrees(soundings.longitude[i], soundings.latitude[i], HEIGHT),
      color: colors[soundings.source[i]],
      pixelSize: 5,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 1,
      show: false
    }));
    // the number of soundings shown (the first, as they are in order of time)
    this.count = 0;
    this.tickListener = viewer.clock.onTick.addEventListener((clock) => this.update(clock.currentTime));
    this.update(viewer.clock.currentTime);
  }

  update(time) {
    const count = _.sortedLastIndex(this.times, Cesium.JulianDate.secondsDifference(time, this.epoch));
    for (let i = this.count; i < count; i++) {
      this.points[i].show = true;
    }
    for (let i = count; i < this.count; i++) {
      this.points[i].show = false;
    }
    this.count = count;
  }

  show(show) {
    this.collection.show = show;
  }

  destroy() {
    this.tickListener();
    viewer.scene.primitives.remove(this.collection);
  }
}
