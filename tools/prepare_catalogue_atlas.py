"""Rebuild the offline catalogue basemap. Normal site builds copy the prepared file.

Use the raw inputs from prepare_branch_territories.py and prepare_regional_boundaries.py.
Pass an all-island Geofabrik OSM extract as the argument. Requires osmium, pyshp and npx.
Source https://download.geofabrik.de/europe/ireland-and-northern-ireland.html
Snapshot ireland-and-northern-ireland-261211.osm.pbf. OSM layers © OpenStreetMap
contributors, ODbL 1.0. Scottish civil parishes © Crown copyright, NRS 1930, OGL.
British counties from Historic County Borders Project. World from Natural Earth.
"""
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile

import osmium
import shapefile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'data/reference/boundaries/raw'
OUT = ROOT / 'tools/branch_territories/catalogue-atlas.json'


def irish_features(source, folder):
    # Retain only boundary relations and named lakes before building the node index.
    subset = folder / 'parishes.osm.pbf'
    lakes = {'Lough Neagh', 'Lough Corrib', 'Upper Lough Erne', 'Lower Lough Erne',
             'Lough Derg', 'Lough Ree', 'Lough Mask', 'Lough Allen', 'Lough Foyle'}
    with osmium.BackReferenceWriter(str(subset), str(source)) as writer:
        for rel in osmium.FileProcessor(str(source), osmium.osm.RELATION):
            if rel.tags.get('boundary') == 'civil_parish' or (
                    rel.tags.get('natural') == 'water' and rel.tags.get('name') in lakes):
                writer.add_relation(rel)
    factory = osmium.geom.GeoJSONFactory()
    for area in osmium.FileProcessor(str(subset)).with_areas():
        if not area.is_area() or area.from_way():
            continue
        tags = area.tags
        name = tags.get('name:en') or tags.get('name')
        if not name:
            continue
        kind = 'ie' if tags.get('boundary') == 'civil_parish' else 'lake'
        yield dict(type='Feature', properties=dict(kind=kind, name=name),
                   geometry=json.loads(factory.create_multipolygon(area)))


def topology(folder, name, inputs, *options):
    target = folder / (name + '.json')
    subprocess.run(['npx', '--yes', '--', 'mapshaper@0.8.22', '-i', *map(str, inputs),
                    *options, '-o', str(target), 'format=topojson', 'precision=0.0001',
                    '-quiet'], check=True)
    data = json.loads(target.read_text())
    layer, = data.pop('objects').values()
    return dict(transform=data['transform'], arcs=data['arcs'], shapes=layer['geometries'])


def join_portions(layer):
    """Join named portions only where they share an edge and a parish name."""
    def polygons(shape):
        return shape['arcs'] if shape['type'] == 'MultiPolygon' else [shape['arcs']]

    def edges(shape):
        return {i if i >= 0 else ~i for polygon in polygons(shape) for ring in polygon for i in ring}

    suffix = re.compile(r' \([^)]* portion\)$', re.I)
    shapes = layer['shapes']
    for shape in shapes.copy():
        name = shape['properties']['name']
        if not suffix.search(name) or shape not in shapes:
            continue
        base = suffix.sub('', name)
        for other in shapes.copy():
            if other is shape or suffix.sub('', other['properties']['name']) != base:
                continue
            if edges(shape) & edges(other):
                shape['arcs'] = polygons(shape) + polygons(other)
                shape['type'] = 'MultiPolygon'
                shape['properties']['name'] = base
                shapes.remove(other)


def main(source):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        ireland = folder / 'ireland.geojson'
        ireland.write_text(json.dumps(dict(type='FeatureCollection', features=list(
            irish_features(source, folder)))))
        # Use the detailed island outline here too. The world overview reduces
        # the Isle of Man to a triangle in the middle of the Irish Sea.
        world = json.loads((RAW / 'regional_countries.geojson').read_text())
        world['features'] = [f for f in world['features']
                             if f['properties']['ADMIN'] not in ('Ireland', 'United Kingdom', 'Isle of Man')]
        admin = RAW / 'ne_10m_admin_1_states_provinces/ne_10m_admin_1_states_provinces.shp'
        with shapefile.Reader(str(admin)) as reader:
            island = next(r for r in reader.iterShapeRecords() if r.record.admin == 'Isle of Man')
            world['features'].append(dict(type='Feature', properties=dict(ADMIN='Isle of Man'),
                                          geometry=island.shape.__geo_interface__))
        (folder / 'countries.geojson').write_text(json.dumps(world))
        atlas = [
            topology(folder, 'parishes', [ireland], '-simplify', 'interval=85', 'keep-shapes'),
            topology(folder, 'scotland', sorted(RAW.glob('sct_cp_*.geojson')), 'merge-files',
                     '-each', 'kind="sct"', '-filter-fields', 'name,kind'),
            topology(folder, 'ireland-counties', [RAW / 'counties.geojson'],
                     '-each', 'kind="county",name=NAME_TAG', '-filter-fields', 'name,kind',
                     '-simplify', 'interval=130', 'keep-shapes'),
            topology(folder, 'britain', [RAW / 'hcbp/UKDefinitionA.shp'],
                     '-filter', '!["ANM","ARH","DWN","FRM","LDR","TYN"].includes(HCS_CODE)',
                     '-each', 'kind="county",name=NAME', '-filter-fields', 'name,kind',
                     '-simplify', 'interval=160', 'keep-shapes'),
            topology(folder, 'world', [folder / 'countries.geojson'],
                     '-each', 'kind="world"', '-filter-fields', 'kind'),
        ]
        join_portions(atlas[0])
        for layer in atlas:
            print(len(layer['shapes']), 'shapes', len(layer['arcs']), 'arcs')
        if len(atlas[0]['shapes']) < 2000 or len(atlas[1]['shapes']) < 800:
            raise ValueError('Incomplete civil parish coverage')
        OUT.write_text(json.dumps(atlas, separators=(',', ':'), ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
