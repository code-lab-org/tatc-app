// Accesses of target points by satellites (overflight).

import { design } from "../design-state.js";
import { showResultsTable } from "../index.js";
import { viewer } from "../viewer.js";
import { InputError } from "./options.js";
import { fixed2 } from "./results.js";

export const ACCESS = {
  label: "Point Access (Overflight)",
  description: "Accesses of selected target points by each satellite, with lines of sight " +
    "animated during each access and a table of access windows.",
  region: false,
  grid: false,
  endpoint: "/analyze/overflight",
  readInputs: function(base) {
    if (design.targets.length == 0) {
      throw new InputError("Add at least one target point.");
    }
    return _.assign(base, {
      points: _.map(design.targets, function(target, i) {
        return { id: i, latitude: target.latitude, longitude: target.longitude };
      }),
      omit_solar: !$("#access-solar").is(":checked")
    });
  },
  writeInputs: function(request) {
    $("#access-solar").prop("checked", !request.omit_solar);
  },
  showData: function(analysis) {
    const result = analysis.result;
    const ids = _.map(result.points.features, function(f) { return f.properties.id; });
    const hashes = _.map(result.points.features, function(f) { return f.properties.point_id; });
    const columns = [
      { title: "Target", key: "target" },
      { title: "Satellite", key: "satellite" },
      { title: "Instrument", key: "instrument" },
      { title: "Start (UTC)", key: "start" },
      { title: "End (UTC)", key: "end" },
      { title: "Duration (s)", key: "duration_s", format: fixed2 },
      { title: "Max. elevation (°)", key: "platform_alt", format: fixed2 }
    ];
    if (!analysis.payload.omit_solar) {
      columns.push({ title: "Solar elevation (°)", key: "solar_alt", format: fixed2 });
    }
    showResultsTable({
      title: "Point Accesses",
      columns: columns,
      rows: _.map(result.observations.features, function(feature) {
        const p = feature.properties;
        const index = _.indexOf(hashes, p.target_hash);
        return _.assign({}, p, {
          target: index >= 0 ? "Point " + ids[index] : p.target_hash,
          duration_s: (new Date(p.end) - new Date(p.start)) / 1000
        });
      }),
      filename: "point-accesses",
      note: "Click a row to jump the animation to that access.",
      onRowClick: function(row) {
        const start = Cesium.JulianDate.fromIso8601(row.start);
        viewer.clock.currentTime = Cesium.JulianDate.addSeconds(start, -60, new Cesium.JulianDate());
        viewer.clock.shouldAnimate = true;
        $("#results-dialog").modal("hide");
      }
    });
  },
  mapSites: function() {
    return { targets: true };
  }
};
