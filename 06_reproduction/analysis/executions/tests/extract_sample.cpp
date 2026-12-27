// Copy the 300 check markets into one small file.
#include "../records.h"
int main() {
    auto wanted = samplemarkets();
    vector<Fill> out;
    for (int b = 0; b < 32; b++) for (auto& x : readbin<Fill>("../clean/" + to_string(b) + ".bin")) if (wanted.count(x.market)) out.push_back(x);
    savebin(out, "sample.bin");
    cout << out.size() << " trades\n";
}
