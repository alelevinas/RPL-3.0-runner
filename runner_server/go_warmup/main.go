// Compiled while the image is built, only to fill Go's build cache (see the Dockerfile).
// It imports what exercises commonly use, so that a submission doesn't have to compile it.
package main

import (
	_ "bufio"
	_ "bytes"
	_ "cmp"
	_ "errors"
	"fmt"
	_ "math"
	_ "math/rand"
	_ "os"
	_ "slices"
	_ "sort"
	_ "strconv"
	_ "strings"
	_ "time"
	_ "unicode"
	_ "unicode/utf8"
)

func main() {
	fmt.Println("ok")
}
