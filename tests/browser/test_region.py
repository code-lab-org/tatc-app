"""
Browser tests of the region's grid and outline when their requests overlap.
"""

from .helpers import open_analysis_tab, set_checked, wait_for_requests

GENERATED = "!document.querySelector('#region-generate').disabled"


def test_only_latest_grid_is_drawn(page):
    open_analysis_tab(page, "coverage")
    page.evaluate("() => { tatc.generateRegionGrid(); tatc.generateRegionGrid(); }")
    page.wait_for_function(GENERATED)
    count = page.evaluate("() => tatc.gridPoints.length")
    assert count > 0
    page.evaluate("() => tatc.generateRegionGrid()")
    page.wait_for_function(GENERATED)
    assert page.evaluate("() => tatc.gridPoints.length") == count


def test_cancelled_grid_is_not_drawn(page):
    open_analysis_tab(page, "coverage")
    page.evaluate("() => { tatc.generateRegionGrid(); tatc.cancelRegionGrid(); }")
    wait_for_requests(page)
    assert page.evaluate("() => tatc.gridPoints.length") == 0
    assert not page.is_visible("#grid-error")


def test_only_latest_region_outline_is_drawn(page):
    open_analysis_tab(page, "swaths")
    set_checked(page, "#swaths-region-enabled")
    outline = "() => tatc.regionOutline.entities.values.length"
    page.evaluate('() => $("#region-type").val("conus").trigger("change")')
    page.wait_for_function(f"({outline})() > 0")
    wait_for_requests(page)
    expected = page.evaluate(outline)
    page.evaluate("""() => {
        $("#region-type").val("USA").trigger("change");
        $("#region-type").val("conus").trigger("change");
    }""")
    wait_for_requests(page)
    assert page.evaluate(outline) == expected


def test_countries_as_regions(page):
    open_analysis_tab(page, "coverage")
    page.wait_for_function(
        "document.querySelectorAll('#region-countries option').length > 100"
    )
    page.select_option("#region-type", "BRA")
    wait_for_requests(page)
    assert page.evaluate("() => tatc.gridPoints.length") > 0
    assert not page.is_visible("#grid-error")
    # a country smaller than the distance between points has none
    page.select_option("#region-type", "LUX")
    wait_for_requests(page)
    assert page.evaluate("() => tatc.gridPoints.length") == 0
    message = page.inner_text("#grid-error")
    assert "No points of the grid are in the region" in message
    distance = int(message.split("to ")[-1].split(" km")[0])
    page.evaluate(f"() => $('#point-distance').val({distance})")
    page.evaluate("() => tatc.generateRegionGrid()")
    wait_for_requests(page)
    assert page.evaluate("() => tatc.gridPoints.length") > 0
    assert not page.is_visible("#grid-error")


def test_polar_regions_draw(page):
    open_analysis_tab(page, "coverage")
    page.wait_for_function(
        "document.querySelectorAll('#region-countries option').length > 100"
    )
    page.evaluate("""async () => {
        const url = new URL("viewer.js", document.baseURI).href;
        window.viewer = (await import(url)).viewer;
    }""")
    # (Cesium stops rendering, and shows an error, if it cannot draw cells)
    ready = """() => {
        const drawn = _.some(viewer.scene.primitives._primitives, (primitives) =>
            primitives instanceof Cesium.PrimitiveCollection && primitives.length > 0
            && primitives.get(0) instanceof Cesium.GroundPrimitive
            && primitives.get(0).ready);
        return drawn || $(".cesium-widget-errorPanel").length > 0;
    }"""
    for region, latitude in (("global", -80), ("ATA", -80), ("global", 80)):
        page.evaluate(
            """(latitude) => viewer.camera.setView({
                destination: Cesium.Cartesian3.fromDegrees(0, latitude, 1.5e7)
            })""",
            latitude,
        )
        page.select_option("#region-type", region)
        wait_for_requests(page)
        page.wait_for_function(ready)
        assert page.locator(".cesium-widget-errorPanel").count() == 0, region


def test_region_across_antimeridian(page):
    open_analysis_tab(page, "coverage")

    def longitudes(script):
        """
        Gets the longitudes of the mask requested once a script changes it.
        """
        wait_for_requests(page)
        with page.expect_request("**/generate/points") as request:
            page.evaluate(script)
        coordinates = request.value.post_data_json["mask"]["coordinates"][0]
        wait_for_requests(page)
        assert not page.is_visible("#grid-error")
        return [round(longitude, 6) for longitude, _ in coordinates]

    box = """([west, east]) => {
        $("#region-longitude-min").val(west);
        $("#region-longitude-max").val(east);
        $("#region-type").val("latlon").trigger("change");
    }"""
    assert longitudes(f"() => ({box})([170, -170])") == [170, 190, 190, 170, 170]
    assert longitudes(f"() => ({box})([-150, 150])") == [-150, 150, 150, -150, -150]
    # a custom region follows its edges as drawn, the short way
    custom = """(coordinates) => {
        $("#region-type").val("custom").trigger("change");
        $("#edit-coordinates").click();
        $("#region-coordinates").val(JSON.stringify(coordinates));
        $("#edit-coordinates").click();
    }"""
    drawn = "[[170, -10], [-170, -10], [-170, 10], [170, 10]]"
    page.evaluate(f"() => ({custom})({drawn})")
    wait_for_requests(page)
    assert longitudes("() => tatc.generateRegionGrid()") == [170, 190, 190, 170, 170]
