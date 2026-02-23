/*
 * raytracer.c — A compact C ray tracer for the Pocket Server demo.
 * Renders a scene with reflective spheres and a checkered floor.
 * Compiled natively on Google Tensor G4 (Pixel 9 Pro).
 *
 * Compile: gcc -O2 -o raytracer raytracer.c -lm
 * Output:  render.ppm (P6 format)
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WIDTH  800
#define HEIGHT 600
#define MAX_DEPTH 5
#define EPSILON 1e-4
#define INF 1e20
#define PI 3.14159265358979323846

typedef struct { double x, y, z; } Vec3;

Vec3 vec(double x, double y, double z) { return (Vec3){x, y, z}; }
Vec3 vadd(Vec3 a, Vec3 b) { return vec(a.x+b.x, a.y+b.y, a.z+b.z); }
Vec3 vsub(Vec3 a, Vec3 b) { return vec(a.x-b.x, a.y-b.y, a.z-b.z); }
Vec3 vmul(Vec3 a, double t) { return vec(a.x*t, a.y*t, a.z*t); }
Vec3 vmulv(Vec3 a, Vec3 b) { return vec(a.x*b.x, a.y*b.y, a.z*b.z); }
double vdot(Vec3 a, Vec3 b) { return a.x*b.x + a.y*b.y + a.z*b.z; }
double vlen(Vec3 a) { return sqrt(vdot(a, a)); }
Vec3 vnorm(Vec3 a) { double l = vlen(a); return vec(a.x/l, a.y/l, a.z/l); }
Vec3 vreflect(Vec3 v, Vec3 n) { return vsub(v, vmul(n, 2.0 * vdot(v, n))); }
double clamp(double x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }

typedef struct {
    Vec3 center;
    double radius;
    Vec3 color;
    double reflectivity;
    double specular;
    int is_checker; /* floor plane */
} Sphere;

typedef struct {
    Vec3 origin, dir;
} Ray;

typedef struct {
    double t;
    Vec3 point, normal, color;
    double reflectivity, specular;
    int hit;
} Hit;

/* Scene */
#define NUM_SPHERES 6

Sphere spheres[NUM_SPHERES] = {
    /* Large spheres */
    {{0, 1, 8},       1.0,  {0.9, 0.2, 0.3},  0.4, 50, 0},   /* Red */
    {{-2.5, 0.7, 6},  0.7,  {0.2, 0.9, 0.4},  0.3, 30, 0},   /* Green */
    {{2.5, 0.8, 7},   0.8,  {0.3, 0.4, 0.9},  0.5, 80, 0},   /* Blue */
    {{-1, 0.4, 4.5},  0.4,  {1.0, 0.8, 0.2},  0.6, 60, 0},   /* Gold */
    {{1.5, 0.3, 5},   0.3,  {0.9, 0.3, 0.9},  0.7, 90, 0},   /* Purple */
    /* Floor plane (huge sphere) */
    {{0, -1000, 0}, 1000.0, {0.5, 0.5, 0.5},  0.1, 10, 1},
};

Vec3 light_pos = {-5, 8, -2};
Vec3 light_color = {1.0, 0.95, 0.9};
Vec3 ambient = {0.08, 0.08, 0.12};
Vec3 sky_top = {0.1, 0.15, 0.4};
Vec3 sky_bot = {0.02, 0.02, 0.08};

Vec3 sky_color(Vec3 dir) {
    double t = 0.5 * (dir.y + 1.0);
    t = clamp(t);
    return vadd(vmul(sky_bot, 1.0 - t), vmul(sky_top, t));
}

Hit intersect_sphere(Ray ray, Sphere *s) {
    Hit h = {INF, {0,0,0}, {0,0,0}, {0,0,0}, 0, 0, 0};
    Vec3 oc = vsub(ray.origin, s->center);
    double b = vdot(oc, ray.dir);
    double c = vdot(oc, oc) - s->radius * s->radius;
    double disc = b*b - c;
    if (disc < 0) return h;
    double sq = sqrt(disc);
    double t = -b - sq;
    if (t < EPSILON) t = -b + sq;
    if (t < EPSILON) return h;

    h.t = t;
    h.hit = 1;
    h.point = vadd(ray.origin, vmul(ray.dir, t));
    h.normal = vnorm(vsub(h.point, s->center));
    h.reflectivity = s->reflectivity;
    h.specular = s->specular;

    if (s->is_checker) {
        int cx = (int)(floor(h.point.x * 0.5)) & 1;
        int cz = (int)(floor(h.point.z * 0.5)) & 1;
        h.color = (cx ^ cz) ? vec(0.85, 0.85, 0.85) : vec(0.15, 0.15, 0.2);
    } else {
        h.color = s->color;
    }
    return h;
}

Hit trace_scene(Ray ray) {
    Hit closest = {INF, {0,0,0}, {0,0,0}, {0,0,0}, 0, 0, 0};
    for (int i = 0; i < NUM_SPHERES; i++) {
        Hit h = intersect_sphere(ray, &spheres[i]);
        if (h.hit && h.t < closest.t) closest = h;
    }
    return closest;
}

int shadow_test(Vec3 point, Vec3 light_dir, double light_dist) {
    Ray shadow_ray = {vadd(point, vmul(light_dir, EPSILON * 10)), light_dir};
    for (int i = 0; i < NUM_SPHERES; i++) {
        Hit h = intersect_sphere(shadow_ray, &spheres[i]);
        if (h.hit && h.t < light_dist) return 1;
    }
    return 0;
}

Vec3 shade(Ray ray, int depth) {
    if (depth >= MAX_DEPTH) return sky_color(ray.dir);

    Hit h = trace_scene(ray);
    if (!h.hit) return sky_color(ray.dir);

    /* Lighting */
    Vec3 to_light = vsub(light_pos, h.point);
    double light_dist = vlen(to_light);
    Vec3 light_dir = vnorm(to_light);

    Vec3 result = vmulv(h.color, ambient);

    if (!shadow_test(h.point, light_dir, light_dist)) {
        /* Diffuse */
        double diff = clamp(vdot(h.normal, light_dir));
        result = vadd(result, vmulv(vmul(h.color, diff), light_color));

        /* Specular (Blinn-Phong) */
        Vec3 half_vec = vnorm(vadd(light_dir, vmul(ray.dir, -1.0)));
        double spec = pow(clamp(vdot(h.normal, half_vec)), h.specular);
        result = vadd(result, vmul(light_color, spec * 0.5));
    }

    /* Reflection */
    if (h.reflectivity > 0 && depth < MAX_DEPTH) {
        Vec3 refl_dir = vreflect(ray.dir, h.normal);
        Ray refl_ray = {vadd(h.point, vmul(h.normal, EPSILON * 10)), refl_dir};
        Vec3 refl_color = shade(refl_ray, depth + 1);
        result = vadd(vmul(result, 1.0 - h.reflectivity),
                      vmul(refl_color, h.reflectivity));
    }

    return result;
}

int main(void) {
    unsigned char *img = malloc(WIDTH * HEIGHT * 3);
    if (!img) { fprintf(stderr, "Out of memory\n"); return 1; }

    Vec3 cam_pos = vec(0, 2, -3);
    double fov = 60.0;
    double aspect = (double)WIDTH / HEIGHT;
    double scale = tan(fov * 0.5 * PI / 180.0);

    /* Slight camera tilt down */
    Vec3 cam_target = vec(0, 0.5, 8);
    Vec3 cam_dir = vnorm(vsub(cam_target, cam_pos));
    Vec3 cam_right = vnorm(vec(cam_dir.z, 0, -cam_dir.x));
    Vec3 cam_up = vnorm(vec(
        cam_right.y * cam_dir.z - cam_right.z * cam_dir.y,
        cam_right.z * cam_dir.x - cam_right.x * cam_dir.z,
        cam_right.x * cam_dir.y - cam_right.y * cam_dir.x
    ));

    for (int y = 0; y < HEIGHT; y++) {
        for (int x = 0; x < WIDTH; x++) {
            /* Anti-aliasing: 2x2 supersampling */
            Vec3 color = vec(0, 0, 0);
            for (int sy = 0; sy < 2; sy++) {
                for (int sx = 0; sx < 2; sx++) {
                    double px = (2.0 * (x + 0.25 + sx * 0.5) / WIDTH - 1.0) * aspect * scale;
                    double py = (1.0 - 2.0 * (y + 0.25 + sy * 0.5) / HEIGHT) * scale;

                    Vec3 dir = vnorm(vadd(vadd(cam_dir, vmul(cam_right, px)), vmul(cam_up, py)));
                    Ray ray = {cam_pos, dir};
                    color = vadd(color, shade(ray, 0));
                }
            }
            color = vmul(color, 0.25);

            /* Gamma correction */
            int idx = (y * WIDTH + x) * 3;
            img[idx + 0] = (unsigned char)(clamp(pow(color.x, 1.0/2.2)) * 255);
            img[idx + 1] = (unsigned char)(clamp(pow(color.y, 1.0/2.2)) * 255);
            img[idx + 2] = (unsigned char)(clamp(pow(color.z, 1.0/2.2)) * 255);
        }
    }

    FILE *f = fopen("render.ppm", "wb");
    if (!f) { fprintf(stderr, "Cannot open output file\n"); free(img); return 1; }
    fprintf(f, "P6\n%d %d\n255\n", WIDTH, HEIGHT);
    fwrite(img, 1, WIDTH * HEIGHT * 3, f);
    fclose(f);
    free(img);

    printf("Rendered %dx%d with %d-bounce reflections and 4x AA\n", WIDTH, HEIGHT, MAX_DEPTH);
    return 0;
}
