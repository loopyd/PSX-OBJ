#include "bof3objects.h"
#include <assert.h>
#include <string.h>

static bof3objects_result short_once(bof3objects_request r) {
    static unsigned phase = 0;
    if (phase == 0 && r.phase == BOF3OBJECTS_EXECUTE && r.capacity == 2) {
        phase = 1;
        assert(r.outputs[1].capacity > 0);
        r.outputs[1].capacity--;
        for (size_t i=0; i<2; ++i)
            memset(r.outputs[i].data, 0xcc, r.outputs[i].capacity);
        bof3objects_result result = bof3objects_export(r);
        assert(result.status == BOF3OBJECTS_CAPACITY);
        for (size_t i=0; i<2; ++i)
            for (size_t j=0; j<r.outputs[i].capacity; ++j)
                assert(r.outputs[i].data[j] == 0xcc);
        return result;
    }
    if (phase == 1) {
        assert(r.phase == BOF3OBJECTS_COUNT);
        phase = 2;
    }
    return bof3objects_export(r);
}
#define bof3objects_export short_once
