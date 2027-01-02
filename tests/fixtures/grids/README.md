# Grid files for the datum-shift tests

The `.tif` files are PROJ-data's, as `gtx grids fetch` saves them from cdn.proj.org. `tools/oracle/gen_datums.py` copies them here and writes the synthetic NTv2 file.

| File | Bytes | License |
|---|---|---|
| us_noaa_conus.tif | 173029 | Public Domain, from NOAA's National Geodetic Survey |
| us_noaa_MD.tif | 4261 | Public Domain, from NOAA's National Geodetic Survey |
| nl_nsgi_rdtrans2018.tif | 278218 | Creative Commons Attribution 4.0, from [NSGI](https://www.nsgi.nl/) |
| es_ign_SPED2ETV2.tif | 180404 | Derivated from Original IGN Data www.ign.es CC-BY 4.0 |
| gtx_synthetic.gsb | 2528 | Made up by `gen_datums.py`, a parent grid and a child grid with invented shifts |
