// Sample the untouched terrain unless this pixel belongs to a visible hint.
float4 LandmarkTileSample(const PS_INPUT input, float4 nativeSample)
{
    float4 header = SAMPLE_TEX2DLOD(tilemap_sampler, SamplerLinearClampOffsetNoBias, float4(0, 0, 0, 2));
    if (any(abs(header.rgb - float3(1, 0, 1)) > 0.003f))
        return nativeSample;
    float4 check = SAMPLE_TEX2DLOD(tilemap_sampler, SamplerLinearClampOffsetNoBias, float4(1, 0, 0, 2));
    if (any(abs(check - float4(0, 1, 1, 197.0f / 255.0f)) > 0.003f))
        return nativeSample;

    uint packedSize = (uint)round(header.a * 255.0f);
    float2 size = exp2(float2(packedSize / 16u, packedSize % 16u));
    float2 pixel = clamp(input.texture_uv * size, 0.0f, size - 0.01f);
    float4 terrain = SAMPLE_TEX2DLOD(tilemap_sampler, SamplerLinearClampOffsetNoBias, float4(input.texture_uv, 0, 0));
    float2 cell = floor(pixel / 8.0f);
    float2 lookupUV = (cell * 8.0f + 4.0f) / size;
    float entry = SAMPLE_TEX2DLOD(tilemap_sampler, SamplerLinearClampOffsetNoBias, float4(lookupUV, 0, 1)).a;
    uint code = (uint)round(entry * 255.0f);
    if (code == 0u || code > 45u)
        return terrain;

    float visibility = ReadVisibilitySample(input.untransformed_pos).x;
    if (visibility >= 0.98f)
        return terrain;
    uint slot = (code - 1u) / 9u;
    uint part = (code - 1u) % 9u;
    uint columns = (uint)size.x / 128u;
    float2 origin = float2(slot % columns, slot / columns) * 32.0f + 4.0f;
    float2 within = float2(part % 3u, part / 3u) * 8.0f + pixel - cell * 8.0f;
    float2 sheetUV = (origin + within) / (size * 0.25f);
    float4 glyph = SAMPLE_TEX2DLOD(tilemap_sampler, SamplerLinearClampOffsetNoBias, float4(sheetUV, 0, 2));

    // A texture-anchored 4x4 Bayer pattern preserves the encoded sprite palette.
    uint2 pos = (uint2)pixel;
    uint2 lo = pos & 1u;
    uint2 hi = (pos >> 1u) & 1u;
    uint rank = 4u * (2u * (lo.x ^ lo.y) + lo.y) + 2u * (hi.x ^ hi.y) + hi.y;
    float coverage = glyph.a * (1.0f - smoothstep(0.75f, 0.98f, visibility));
    return coverage > (float(rank) + 0.5f) / 16.0f ? float4(glyph.rgb, 1.0f) : terrain;
}
